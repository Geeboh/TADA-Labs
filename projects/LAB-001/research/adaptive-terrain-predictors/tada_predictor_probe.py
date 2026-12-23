#!/usr/bin/env python3
"""Reversible 2D Float32 predictor experiment. No network or file writes.

Run with python3 tada_predictor_probe.py (numpy, matplotlib, zstandard).
Use --gdal for an optional cross-check against the installed GDAL GTiff driver
(requires osgeo.gdal). Pass --full to sweep the transforms at all levels.

Single 256 x 256 single-band tiles. Compares compressed payloads, excluding
masks, metadata, tile index, CRC and selector. The 4-byte BWT primary index
is included. Each predictor starts fresh for every tile. No time claims.
The reference terrain has integer elevations, exactly cast to Float32.
The two synthetic controls have fractional heights and different noise.
All main comparisons use the same Zstd streaming API, unknown input size.
P3+vertical differences consecutive P3-transformed rows modulo 256.
The integer 2D method uses the Lorenzo stencil on ordered raw words, with
ZigZag and a byte shuffle before Zstandard. See the integer-domain approach
of Knorr et al. (ndzip, 2021) and the block sort of Burrows and Wheeler (1994).
None of these inputs are the Tasmanian DEM. This is a standalone experiment.
"""
import argparse
import hashlib
import struct
from pathlib import Path
import numpy as np
import zstandard as zstd

N = 256
LEVELS = (-4, -1, 1, 3, 6, 9, 12, 15, 19, 22)
U32 = np.dtype("uint32")
SIGN = np.uint32(1 << 31)


def fixtures():
    from matplotlib import get_data_path
    p = Path(get_data_path()) / "sample_data" / "jacksboro_fault_dem.npz"
    with np.load(p, allow_pickle=False) as data:
        dem = data["elevation"]
        y, x = [(k - N) // 2 for k in dem.shape]
        sample = dem[y:y+N, x:x+N].astype(np.float32)
        if not np.array_equal(sample, dem[y:y+N, x:x+N]):
            raise ValueError("Unexpected DEM precision")
        yield "Jacksboro (integer source)", sample
    y, x = np.mgrid[:N, :N]
    hill = 375 + 0.12*x + 0.21*y + 28*np.sin(x/34.0)*np.cos(y/42.0)
    noise = np.random.default_rng(34).standard_normal((N, N))
    for sigma in (0.0, 0.05):
        yield f"Synthetic hills (noise SD {sigma} m)", (hill + sigma*noise).astype(np.float32)


def delta(a, axis):
    b = a.copy()
    if axis == 1:
        b[:, 1:] -= a[:, :-1]
    else:
        b[1:] -= a[:-1]
    return b


def integrate(a, axis):
    return np.cumsum(a, axis=axis, dtype=a.dtype)


def p3(a):
    # One-band TIFF floating-point predictor, byte significance first.
    h, w = a.shape
    row = a.astype(">f4", copy=False).view(np.uint8).reshape(h, w, 4)
    return delta(row.transpose(0, 2, 1).reshape(h, 4*w), 1)


def unp3(data, shape):
    h, w = shape
    row = integrate(np.frombuffer(data, np.uint8).reshape(h, 4*w), 1)
    u = row.reshape(h, 4, w).transpose(0, 2, 1).copy()
    return u.view(">f4").reshape(shape).astype(np.float32)


def words(a, two_d):
    # Order the raw IEEE words monotonically across zero. No float arithmetic.
    v = a.view(U32)
    ordered = v ^ np.where(v & SIGN, np.uint32(0xffffffff), SIGN)
    d = delta(ordered, 1)
    if two_d:
        d = delta(d, 0)
    # Zigzag signed residues in the ring modulo 2^32, then separate bytes.
    zz = (d << 1) ^ (np.uint32(0) - (d >> 31))
    return zz.astype(">u4").view(np.uint8).reshape(-1, 4).T.tobytes()


def unwords(data, shape, two_d):
    b = np.frombuffer(data, np.uint8).reshape(4, -1).T.copy()
    zz = b.view(">u4").reshape(shape).astype(U32)
    ordered = (zz >> 1) ^ (np.uint32(0) - (zz & 1))
    if two_d:
        ordered = integrate(ordered, 0)
    ordered = integrate(ordered, 1)
    v = ordered ^ np.where(ordered & SIGN, SIGN, np.uint32(0xffffffff))
    return v.view(np.float32)


def mtf(data, inverse=False):
    alphabet = list(range(256))
    out = bytearray()
    for x in data:
        rank = x if inverse else alphabet.index(x)
        symbol = alphabet.pop(rank)
        out.append(symbol if inverse else rank)
        alphabet.insert(0, symbol)
    return bytes(out)


def bwt(data):
    # Sort cyclic rotations by doubling the ranked prefix at each pass.
    vals = np.frombuffer(data, np.uint8)
    ranks = vals.astype(np.uint64)
    width = 1
    while width < len(data):
        keys = (ranks << 32) | np.roll(ranks, -width)
        order = np.argsort(keys, kind="stable")
        s = keys[order]
        ranks[order] = np.cumsum(np.r_[False, s[1:] != s[:-1]], dtype=np.uint64)
        if ranks[order[-1]] == len(data) - 1:
            break
        width *= 2
    primary = int(np.flatnonzero(order == 0)[0])
    return struct.pack("<I", primary), vals[order-1].tobytes()


def unbwt(header, data):
    pos, = struct.unpack("<I", header)
    order = np.argsort(np.frombuffer(data, np.uint8), kind="stable")
    out = bytearray()
    for _ in data:
        pos = order[pos]
        out.append(data[pos])
    return bytes(out)


def candidates(a):
    shape = a.shape
    base = p3(a)
    yield "P3", b"", base.tobytes(), lambda raw: unp3(raw, shape)
    def undo_vertical(raw):
        v = np.frombuffer(raw, np.uint8).reshape(base.shape)
        return unp3(integrate(v, 0).tobytes(), shape)
    yield "P3+vertical", b"", delta(base, 0).tobytes(), undo_vertical
    yield "1D-words", b"", words(a, False), lambda raw: unwords(raw, shape, False)
    raw2 = words(a, True)
    decode = lambda raw: unwords(raw, shape, True)
    yield "2D-words", b"", raw2, decode
    yield "2D+MTF", b"", mtf(raw2), lambda raw: decode(mtf(raw, True))
    hdr, sorted_bytes = bwt(raw2)
    yield "2D+BWT", hdr, sorted_bytes, lambda raw: decode(unbwt(hdr, raw))
    yield "2D+BWT+MTF", hdr, mtf(sorted_bytes), lambda raw: decode(unbwt(hdr, mtf(raw, True)))


def stream(payload, level):
    obj = zstd.ZstdCompressor(level=level).compressobj()
    return obj.compress(payload) + obj.flush()


def verify_gdal(a):
    from osgeo import gdal
    gdal.UseExceptions()
    path = "/vsimem/tada-p3-control.tif"
    opts = ["TILED=YES", "BLOCKXSIZE=256", "BLOCKYSIZE=256", "PREDICTOR=3", "COMPRESS=ZSTD"]
    frames = []
    for extra in ([], ["ZSTD_LEVEL=9"]):
        ds = gdal.GetDriverByName("GTiff").Create(path, N, N, 1, gdal.GDT_Float32, options=opts+extra)
        ds.GetRasterBand(1).WriteRaster(0, 0, N, N, a.tobytes(), buf_type=gdal.GDT_Float32)
        ds = None
        ds = gdal.Open(path)
        if ds.ReadRaster() != a.tobytes() or ds.GetMetadata("IMAGE_STRUCTURE").get("PREDICTOR") != "3":
            raise RuntimeError("GTiff round trip or predictor mismatch")
        band = ds.GetRasterBand(1)
        off, size = [int(band.GetMetadataItem("BLOCK_"+k+"_0_0", "TIFF")) for k in ("OFFSET", "SIZE")]
        h = gdal.VSIFOpenL(path, "rb")
        gdal.VSIFSeekL(h, off, 0)
        frame = bytes(gdal.VSIFReadL(1, size, h))
        gdal.VSIFCloseL(h)
        band = ds = None
        gdal.Unlink(path)
        if zstd.ZstdDecompressor().decompress(frame, max_output_size=a.nbytes) != p3(a).tobytes():
            raise RuntimeError("Predictor bytes differ from GDAL/libtiff")
        frames.append(frame)
    print(gdal.VersionInfo("--version"), "P3 bytes match, default == explicit 9:",
          frames[0] == frames[1], "stored level 9 tile bytes:", len(frames[1]))
    print("GDAL level 9 stored tile == streaming P3 frame:",
          frames[1] == stream(p3(a).tobytes(), 9))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gdal", action="store_true")
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    print("numpy", np.__version__, "zstandard", zstd.__version__, "zstd", zstd.ZSTD_VERSION)
    bits = np.array([0, 0x80000000, 0x7f800000, 0xff800000, 0x7fc12345, 0x7fa11234,
                     1, 0x80000001, 0xbf800000, 0x3f800000, 0xffffffff, 0x7f7fffff], U32)
    special = bits.reshape(3, 4).view(np.float32)
    count = 0
    for title, a in [("Special bits", special), *fixtures()]:
        print("\n", title, hashlib.sha256(a.tobytes()).hexdigest())
        if args.gdal and title != "Special bits":
            verify_gdal(a)
        print("method".ljust(15), *[str(k).rjust(7) for k in LEVELS])
        for name, hdr, payload, undo in candidates(a):
            row = []
            for level in LEVELS:
                if level != 9 and not args.full and name not in ("P3", "2D-words"):
                    row.append("      -")
                    continue
                frame = stream(payload, level)
                decoded = undo(zstd.ZstdDecompressor().decompress(frame, max_output_size=a.nbytes))
                if decoded.tobytes() != a.tobytes():
                    raise RuntimeError(f"Bit mismatch in {title}, {name}, {level}")
                row.append(str(len(hdr)+len(frame)).rjust(7))
                count += 1
            print(name.ljust(15), *row)
    print(count, "exact round trips")


if __name__ == "__main__":
    main()
