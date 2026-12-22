"""Run bounded operations on read-only streams with descriptor stat checks."""

import os
from pathlib import Path

SOURCE_ROOT_ENV = "LAB001_SOURCE_ROOT"


def source_root() -> Path:
    value = os.environ.get(SOURCE_ROOT_ENV)
    if not value:
        raise RuntimeError(f"set {SOURCE_ROOT_ENV} to the authoritative source directory")
    root = Path(value).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(root)
    return root


def _source_path(relative_path: str | Path) -> Path:
    root = source_root()
    path = (root / relative_path).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"source path escapes configured root: {relative_path}")
    path = path.resolve(strict=True)
    if not path.is_file():
        raise FileNotFoundError(path)
    return path


def _stat_signature(file) -> tuple[int, int, int, int, int]:
    stat = os.fstat(file.fileno())
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


class _ReadOnlyStream:
    __slots__ = ("__stream",)

    def __init__(self, stream):
        self.__stream = stream

    def read(self, size=-1):
        return self.__stream.read(size)

    def seek(self, offset, whence=0):
        return self.__stream.seek(offset, whence)

    def tell(self):
        return self.__stream.tell()

    def readable(self):
        return True

    def seekable(self):
        return True

    def writable(self):
        return False


def run_read_only(relative_path: str | Path, operation):
    """Run callbacks with an accidental-write-resistant stream and stat checks.

    This wrapper is not a security boundary; path-required GDAL still needs
    driver safeguards or a read-only mount.
    """
    with _source_path(relative_path).open("rb") as source:
        before = _stat_signature(source)
        result = operation(_ReadOnlyStream(source))
        after = _stat_signature(source)
        if before != after:
            raise RuntimeError("source changed during operation")
        return result
