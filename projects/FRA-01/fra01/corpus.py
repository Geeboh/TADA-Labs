"""Offline FRA-01 fixtures and read-only, verified local manifests."""

import hashlib
import json
import os
import random
import re
import stat
from contextlib import contextmanager
from pathlib import Path


VERSION = "fra01-synthetic-v1"
MANIFEST = "fra01-corpus-v1"
FILE_LIMIT = 16 << 20
TOTAL_LIMIT = 64 << 20
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")


def _orbit(first: int, length: int) -> bytes:
    data = bytearray()
    x = first
    for _ in range(length):
        data.append(x)
        x = (3 * x + 1) % 256
    return bytes(data)


def samples(split: str) -> dict[str, bytes]:
    """Generate exactly one partition. The final test is never a search input."""
    if split == "discovery":
        return {
            "orbit-d": _orbit(0, 4096),
            "ascending": bytes(range(256)) * 12,
            "alternating": bytes([0x06, 0x53]) * 1024,
            "uniform-d": random.Random(4242).randbytes(3072),
        }
    if split == "validation":
        # 2/3 mod 4 never mix with the 0/1 mod 4 training orbit.
        ring = bytearray(_orbit(2, 4093))
        for i in range(131, len(ring), 137):
            ring[i] ^= 0x80
        return {
            "orbit-v-with-errors": bytes(ring),
            "descending": bytes(reversed(range(256))) * 12,
            "constant-runs": b"".join(bytes([n]) * 128 for n in range(16)),
            "biased-v": bytes(random.Random(87).choices(range(16), k=3072)),
        }
    if split == "test":
        a, b = 0, 1
        fib = bytearray()
        for _ in range(3073):
            fib.append(a)
            a, b = b, (a + b) % 256
        return {
            "fibonacci": bytes(fib),
            "sensor-text": b"".join(
                f"node={i % 11:02d},sample={i:04d},adc={(17*i) % 1024:04d}\n".encode("ascii")
                for i in range(128)
            ),
            "height-grid": bytes(
                (x * x // 11 + y * y // 7 + x * y // 53) % 256
                for y in range(64) for x in range(64)
            ),
            "sparse-flags": bytes(255 if i % 97 == 0 else 0 for i in range(2049)),
        }
    raise ValueError("unknown corpus split")


def _unique(pairs):
    item = dict(pairs)
    if len(item) != len(pairs):
        raise ValueError("duplicate JSON key")
    return item


def _validate(raw: bytes) -> list[dict]:
    try:
        manifest = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except RecursionError as exc:
        raise ValueError("manifest nesting limit") from exc
    if not isinstance(manifest, dict) or set(manifest) != {"schema", "files"}:
        raise ValueError("invalid manifest")
    entries = manifest["files"]
    if (manifest["schema"] != MANIFEST or not isinstance(entries, list)
            or not 1 <= len(entries) <= 256):
        raise ValueError("invalid manifest schema or count")
    labels, paths, total = set(), set(), 0
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {
            "id", "path", "size", "sha256", "provenance", "licence"
        }:
            raise ValueError("invalid file entry")
        size = entry["size"]
        if type(size) is not int or not 0 <= size <= FILE_LIMIT:
            raise ValueError("invalid file size")
        total += size
        if total > TOTAL_LIMIT:
            raise ValueError("corpus too large")
        for key in ("id", "path", "sha256", "provenance", "licence"):
            if not isinstance(entry[key], str) or not entry[key].strip() or "\0" in entry[key]:
                raise ValueError(f"invalid {key}")
        name, path = entry["id"], entry["path"]
        if not NAME.fullmatch(name) or name in labels or path in paths:
            raise ValueError("invalid ID, duplicate ID or repeated path")
        if "\\" in path or any(p in {"", ".", ".."} for p in path.split("/")):
            raise ValueError("expected a relative path below the manifest")
        if not re.fullmatch(r"[a-f0-9]{64}", entry["sha256"]):
            raise ValueError("invalid sha256")
        labels.add(name)
        paths.add(path)
    return entries


def _read(path, limit):
    """Use descriptor-relative traversal. Never follow links or wait on a pipe."""
    fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY, dir_fd=fd)
            os.close(fd)
            fd = child
        if not stat.S_ISREG(os.stat(path.name, dir_fd=fd, follow_symlinks=False).st_mode):
            raise ValueError("expected a regular, non-symlink file")
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_NOATIME", 0)
        with os.fdopen(os.open(path.name, flags, dir_fd=fd), "rb") as stream:
            start = os.fstat(stream.fileno())
            if not stat.S_ISREG(start.st_mode) or start.st_size > limit:
                raise ValueError("not a bounded regular file")
            data = stream.read(limit + 1)
            end = os.fstat(stream.fileno())
        current = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
    finally:
        os.close(fd)

    def identity(info):
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns

    if len(data) != start.st_size or identity(start) != identity(end) or identity(end) != identity(current):
        raise ValueError("source changed during read")
    return data, identity(start), hashlib.sha256(data).hexdigest()


@contextmanager
def external(manifest_path, *, audit=None, max_bytes=TOTAL_LIMIT, max_cases=256,
             manifest_bytes=1 << 20, expected_manifest=None):
    """Yield verified bytes, then recheck sources even on failed benchmarks.

    Keep audit events private. They contain paths and operator-supplied metadata.
    """
    manifest = Path(manifest_path).absolute()
    opened = []

    def observe(path, limit, phase, metadata):
        event = {**metadata, "path": str(path), "phase": phase}
        try:
            data, identity, digest = _read(path, limit)
        except (OSError, ValueError):
            if audit is not None:
                audit({**event, "error": "unreadable or unstable"})
            raise
        if phase == "before":
            opened.append((path, limit, metadata, identity, digest))
        if audit is not None:
            audit({**event, "observed_size": len(data), "observed_sha256": digest})
        return data, identity, digest

    try:
        raw, _, _ = observe(manifest, min(manifest_bytes, 1 << 20), "before", {"kind": "manifest"})
        if expected_manifest is not None and raw != expected_manifest:
            raise ValueError("known manifest differs from pin")
        entries = _validate(raw)
        if len(entries) > max_cases or sum(e["size"] for e in entries) > max_bytes:
            raise ValueError("input exceeds experiment budget")
        cases = {}
        for entry in entries:
            data, _, digest = observe(manifest.parent / entry["path"], entry["size"], "before", entry)
            if len(data) != entry["size"] or digest != entry["sha256"]:
                raise ValueError("corpus pin mismatch for " + entry["id"])
            cases[entry["id"]] = data
        yield cases
    finally:
        failures = []
        for path, limit, metadata, previous, pinned in opened:
            try:
                _, current, digest = observe(path, limit, "after", metadata)
                if current != previous or digest != pinned:
                    failures.append(str(path))
            except (OSError, ValueError):
                failures.append(str(path))
        if failures:
            raise ValueError(f"source changed or became unavailable: {failures}")
