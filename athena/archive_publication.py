"""Adaptive, bounded durable publication of *reconstructible* archive staging.

Storage identity is advisory, never a durability exemption. Each file must
be fsynced, and the shared directory fsynced, before the registry commits.
No global sync, ZFS property change, or filesystem-specific correctness path.
"""
from collections import deque
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor
from hashlib import file_digest
import os
from pathlib import Path
import re
import stat
import tempfile
import time

from . import doctor_verify as v, result_journal as journal

FILESYSTEMS = ("zfs", "ext4", "xfs", "btrfs", "tmpfs", "overlay", "fuse", "nfs", "unknown")
MAX_GROUP = 8
MAX_GROUP_BYTES = 128 << 20
MAX_SYNC_WORKERS = 4


def filesystem(path, *, mountinfo=None):
    """Detect the visible mount, not an assumed underlying physical device."""
    try:
        path = str(Path(path).resolve(strict=True))
        if mountinfo is None:
            with open("/proc/self/mountinfo", encoding="utf8") as stream:
                mountinfo = stream.read(1 << 20)
        best, result = -1, "unknown"
        for line in mountinfo.splitlines():
            left, right = line.split(" - ", 1)
            mount = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), left.split()[4])
            if (path == mount or path.startswith(mount.rstrip("/") + "/")) and len(mount) >= best:
                best, result = len(mount), right.split()[0]
        return result if result in FILESYSTEMS else "unknown"
    except (OSError, ValueError, IndexError):
        return "unknown"


class Group:
    """Compare complete groups, retaining only measured gains.

    Start with one window, then probe four on detected native ZFS or two
    elsewhere once repeated measurements show expensive barriers.
    The hard memory/row/segment format caps remain independent.
    """
    def __init__(self, fs):
        self.limit = 1
        self.initial_probe = 4 if fs == "zfs" else 2
        self.samples = deque(maxlen=3)
        self.baseline = None
        self.cooldown = 0

    def observe(self, windows, rows, size, elapsed, sync_seconds, pressure=False, *, byte_capped=False):
        if pressure == "memory pressure":
            self.limit = max(1, self.limit // 2)
            self.samples.clear()
            self.baseline = None
            self.cooldown = 8
            return
        if (windows != self.limit and not byte_capped) or not rows or not size or elapsed <= 0:
            return
        shape = size / rows
        if self.samples and not .67 <= shape / self.samples[-1][0] <= 1.5:
            self.samples.clear()
        self.samples.append((shape, rows / elapsed, sync_seconds / elapsed))
        if len(self.samples) < 3:
            return
        if self.cooldown:
            self.cooldown -= 1
            return
        rate = sum(r[1] for r in self.samples) / 3
        wait = sum(r[2] for r in self.samples) / 3
        if self.baseline is not None:
            old, old_shape, old_rate = self.baseline
            if not .67 <= shape / old_shape <= 1.5 or rate < old_rate * 1.05:
                self.limit = old
            self.baseline = None
            self.cooldown = 8
            self.samples.clear()
            return
        target = self.limit
        if wait >= .2 and self.limit < MAX_GROUP:
            target = min(MAX_GROUP, self.initial_probe if self.limit == 1 else self.limit * 2)
        elif wait < .1 and self.limit > 1:
            target = max(1, self.limit // 2)
        if target != self.limit:
            self.baseline = self.limit, shape, rate
            self.limit = target
            self.samples.clear()


def recover_staged_link(directory, target, size, digest):
    """Resume an interrupted link/unlink of an *unregistered* verified file.

    Only remove the second link if it is an owner-private exact staging
    artifact from this archive. Never unlink the final name or other files.
    Caller holds exclusive authority and must exclude registered segments.
    """
    info = target.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o077 or info.st_nlink != 2 or info.st_size != size):
        return False
    with os.fdopen(os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK), "rb") as f:
        opened = os.fstat(f.fileno())
        if ((opened.st_dev, opened.st_ino, opened.st_nlink, opened.st_size)
                != (info.st_dev, info.st_ino, 2, size) or file_digest(f, "sha256").hexdigest() != digest):
            return False
    matches = []
    for entry in directory.glob(".prepare-*"):
        st = entry.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
            continue
        path = entry / "segment.parquet"
        try:
            other = path.lstat()
        except FileNotFoundError:
            continue
        if (other.st_dev, other.st_ino) == (info.st_dev, info.st_ino):
            matches.append(path)
    if len(matches) != 1 or list(matches[0].parent.iterdir()) != matches:
        return False
    matches[0].unlink()
    matches[0].parent.rmdir()
    # Both names now belong only to the archive directory durability
    # boundary. The final link remains and will be fsynced before commit.
    return True


def clear_empty_staging(directory):
    """Only remove empty owner-private conversion scratch directories."""
    for path in directory.glob(".prepare-*"):
        st = path.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
            continue
        # Never recursively delete or remove a directory containing evidence.
        try:
            path.rmdir()
        except OSError as exc:
            import errno
            if exc.errno not in (errno.ENOTEMPTY, errno.EEXIST):
                raise


def _sync_file(item):
    path, size = item
    with os.fdopen(v._safe_fd(path, os.O_RDONLY), "rb") as stream:
        if os.fstat(stream.fileno()).st_size != size:
            raise ValueError("Staged Parquet segment size differs")
        os.fsync(stream.fileno())


class Publication:
    """A pending set of verified files; registry transaction is still private."""
    def __init__(self, directory):
        self.directory = directory
        self.files = {}
        self.bytes = 0
        self.scratch = ExitStack()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return self.scratch.__exit__(*exc)

    def stage(self):
        return Path(self.scratch.enter_context(tempfile.TemporaryDirectory(
            prefix=".prepare-",dir=self.directory))) / "segment.parquet"

    def add(self, file, size, path=None):
        if file in self.files or len(self.files) >= MAX_GROUP:
            raise ValueError("Invalid publication group")
        self.files[file] = (self.directory / (file + ".parquet") if path is None else path, size)
        self.bytes += size

    def path(self, file):
        item=self.files.get(file)
        return item[0] if item is not None else self.directory / (file + ".parquet")

    def flush(self, operation=None):
        if not self.files:
            return 0.
        started = time.monotonic()
        if operation:
            operation.sync_workers=min(MAX_SYNC_WORKERS,len(self.files))
            operation.mark("file sync")
        items = list(self.files.values())
        # Concurrent *per-file* durability barriers, not a whole-pool sync.
        # The executor joins all issued work on exceptions/cancellation.
        if len(items) == 1:
            _sync_file(items[0])
        else:
            with ThreadPoolExecutor(max_workers=min(MAX_SYNC_WORKERS, len(items))) as pool:
                list(pool.map(_sync_file, items))
        # Never expose a final content-addressed name before file durability.
        # A crash before this point leaves only private reconstructible scratch.
        if operation:
            operation.sync_workers=0
            operation.mark("directory sync")
        for file,(path,size) in self.files.items():
            target=self.directory / (file+".parquet")
            if path!=target:
                os.link(path,target)   # no overwrite of an immutable file
                path.unlink()
        # Remove temporary directories BEFORE the parent directory barrier.
        self.scratch.close()
        journal.sync_directory(self.directory)
        return time.monotonic() - started
