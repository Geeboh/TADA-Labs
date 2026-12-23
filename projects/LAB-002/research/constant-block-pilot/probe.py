#!/usr/bin/env python3
"""TADA Idea Lab | LAB-002 / IDEA-042O. Read-only, decoded RGB pilot.
Run with the unmodified TADA-Tessera-Design-Pack-v0.1.zip as the only argument.
Writes JSON to stdout. No network, extraction, image edits or source writes.
"""
import hashlib
import io
import json
from pathlib import Path
import platform
import sys
import zipfile

import numpy as np
import PIL
from PIL import Image, features
import zstandard as zstd

PACK = "0d29c0e9d7133caa11497d23b31543ddaf15d92deec9de7bb9e821ab19abcf00"
ROOT = "TADA-Tessera-Design-Pack-v0.1/"
SIDES = (8, 16, 32, 64)
LEVELS = (3, 9, 19)
# Fixed configuration per run. Tag 0 means raster, 1..4 dense blocks, 5..8 sparse.
TAGS = [("raster", 256)] + [(mode, n) for mode in ("dense", "sparse") for n in SIDES]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def require(ok, why):
    if not ok:
        raise ValueError(why)


def sources(path):
    archive = path.read_bytes()
    require(sha(archive) == PACK, "Expected the original design pack v0.1")
    with zipfile.ZipFile(io.BytesIO(archive)) as pack:
        def read(name):
            return pack.read(ROOT + name)

        sums = read("SHA256SUMS.txt").decode().splitlines()
        for line in sums:
            ref, name = line.split(maxsplit=1)
            require(sha(read(name)) == ref, name)
        manifest = json.loads(read("evidence/sample/manifest.json"))
        selected = [m for m in manifest if m["z"] in (13, 14)]
        require(len(selected) == 20, "Expected twenty primary JPEGs")
        output = []
        for m in selected:
            name = m["local_path"]
            data = read("evidence/" + name)
            require(sha(data) == m["sha256"] and len(data) == m["bytes"], name)
            with Image.open(io.BytesIO(data)) as im:
                require(im.format == "JPEG" and im.size == (256, 256)
                        and im.mode == "RGB" and "transparency" not in im.info, name)
                pixels = np.asarray(im, dtype=np.uint8).copy()
            output.append(({"tile": name, "label": m["label"], "source_bytes": len(data),
                            "source_sha256": sha(data), "rgb_sha256": sha(pixels.tobytes())}, pixels))
    return output, len(sums)


def blocks(a, n):
    k = 256 // n
    return a.reshape(k, n, k, n, 3).transpose(0, 2, 1, 3, 4).reshape(k*k, n, n, 3)


def solid(b):
    return (b.min(axis=(1, 2)) == b.max(axis=(1, 2))).all(axis=1)


def encode(a, tag, compressor):
    mode, n = TAGS[tag]
    b = blocks(a, n)
    header = b""
    if mode == "sparse":
        mask = solid(b)
        header = np.packbits(mask, bitorder="big").tobytes() + b[mask, 0, 0, :].tobytes()
        b = b[~mask]
    # Horizontal per-channel differences modulo 256. Predictor resets each block row.
    delta = b.copy()
    delta[:, :, 1:, :] -= b[:, :, :-1, :]
    return bytes([tag]) + compressor.compress(header + delta.tobytes())


def decode(packet):
    tag = packet[0]
    require(tag < len(TAGS), "Unknown mode")
    mode, n = TAGS[tag]
    k = 256 // n
    size = k*k
    data = zstd.ZstdDecompressor().decompress(packet[1:], allow_extra_data=False)
    out = np.empty((size, n, n, 3), dtype=np.uint8)
    mask = np.zeros(size, dtype=bool)
    offset = 0
    if mode == "sparse":
        offset = (size + 7) // 8
        mask = np.unpackbits(np.frombuffer(data, np.uint8, offset), bitorder="big").astype(bool)
        count = int(mask.sum())
        colors = np.frombuffer(data, np.uint8, 3*count, offset).reshape(count, 1, 1, 3)
        out[mask] = colors
        offset += 3*count
    residual = np.frombuffer(data, np.uint8, offset=offset).reshape(int((~mask).sum()), n, n, 3)
    out[~mask] = residual.cumsum(axis=2, dtype=np.uint8)
    return out.reshape(k, k, n, n, 3).transpose(0, 2, 1, 3, 4).reshape(256, 256, 3)


def probe(path):
    samples, checked = sources(path)
    rows = []
    for meta, a in samples:
        meta["constant_blocks"] = {str(n): int(solid(blocks(a, n)).sum()) for n in (*SIDES, 256)}
        meta["bytes"] = {}
        rows.append(meta)
    summary = {}
    verified = 0
    for level in LEVELS:
        compressor = zstd.ZstdCompressor(level=level, write_checksum=True, threads=0)
        totals = {}
        for meta, a in samples:
            sizes = {}
            for tag, (mode, n) in enumerate(TAGS):
                frame = encode(a, tag, compressor)
                require(np.array_equal(a, decode(frame)), f"Failed {meta['tile']} mode {tag}")
                verified += 1
                key = mode if mode == "raster" else f"{mode}_{n}"
                sizes[key] = len(frame)
            # Descriptive minimum only. Count every tag and frame. Encoder search cost unmeasured.
            sizes["best_dense"] = min(v for k, v in sizes.items() if not k.startswith("sparse"))
            sizes["best_all"] = min(sizes.values())
            meta["bytes"][str(level)] = sizes
            for key, value in sizes.items():
                totals[key] = totals.get(key, 0) + value
        summary[str(level)] = totals
    return {
        "scope": "EOX 2025 primary z13-14 only. Decoded RGB equality. No JPEG reconstruction or NoData mask.",
        "accounting": "One mode byte and one checksummed Zstandard frame per tile, including any bitmap and colours. No global index.",
        "pack_sha256": PACK, "checksums_verified": checked,
        "versions": {"python": platform.python_version(), "pillow": PIL.__version__,
                     "libjpeg_turbo": features.version_feature("libjpeg_turbo"), "numpy": np.__version__,
                     "zstandard": zstd.__version__, "libzstd": list(zstd.ZSTD_VERSION)},
        "tiles": len(rows), "unique_jpegs": len({r["source_sha256"] for r in rows}),
        "jpeg_bytes": sum(r["source_bytes"] for r in rows), "rgb_round_trips_verified": verified,
        "block_counts": {str(n): {"constant": sum(r["constant_blocks"][str(n)] for r in rows),
                                   "total": len(rows)*(256//n)**2} for n in (*SIDES, 256)},
        "packet_totals_by_zstd_level": summary, "per_tile": rows,
    }


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python3 probe.py TADA-Tessera-Design-Pack-v0.1.zip")
    print(json.dumps(probe(Path(sys.argv[1])), indent=2))
