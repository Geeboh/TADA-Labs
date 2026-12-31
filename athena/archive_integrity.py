"""Owner-approved separation of release admission and physical archive scrubs.

An authenticated receipt is reusable only while the *opened inode* is
kernel-immutable, with the same identity and an unexpired actual byte hash.
No stat-only or claimed-digest reuse. The local store has no SQL authority.
"""
from contextlib import contextmanager, closing, redirect_stdout
from dataclasses import asdict, dataclass
import errno
import fcntl
from hashlib import file_digest, sha256
import hmac
import json
import os
from pathlib import Path
import secrets
import stat
import struct
import subprocess
import sys
import tempfile
import time

from . import doctor_verify as v, result_journal as journal

# Linux UAPI: _IOR/_IOW('f', 1/2, long), FS_IMMUTABLE_FL.
_LONG = struct.calcsize("l")
_GET = 0x80006601 | (_LONG << 16)
_SET = 0x40006602 | (_LONG << 16)
_IMMUTABLE = 0x10
_UNSUPPORTED = {errno.ENOTTY, errno.EOPNOTSUPP, errno.ENOSYS, errno.EINVAL}
_CANNOT_GET = _UNSUPPORTED | {errno.EPERM, errno.EACCES}
_CANNOT_SET = _CANNOT_GET | {errno.EROFS}
SCRUB_INTERVAL = 86400
MAX_AGE = 7 * SCRUB_INTERVAL
MAX_RECEIPT = 32 << 20
SCRUB_BYTES_PER_SECOND = 32 << 20


def flags(fd):
    buf = bytearray(_LONG)
    try:
        fcntl.ioctl(fd, _GET, buf, True)
    except OSError as exc:
        if exc.errno in _CANNOT_GET:
            return None
        raise
    return struct.unpack_from("=I", buf)[0]


def set_flags(fd, value):
    buf = bytearray(_LONG)
    struct.pack_into("=I", buf, 0, value)
    fcntl.ioctl(fd, _SET, buf, True)


def identity(st):
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]


def token(fd):
    value = flags(fd)
    if value is None or not value & _IMMUTABLE:
        return None
    return ["linux-immutable-v1", *identity(os.fstat(fd))]


def enable(fd):
    """Only called after explicit offline opt-in or its future publications."""
    current = flags(fd)
    if current is None:
        return False
    if not current & _IMMUTABLE:
        try:
            set_flags(fd, current | _IMMUTABLE)
        except OSError as exc:
            if exc.errno in _CANNOT_SET:
                return False
            raise
        os.fsync(fd)
    if token(fd) is None:
        raise ValueError("Archive immutable flag did not persist")
    return True


def probe(directory):
    """Actually exercise enforcement and re-sealing on a disposable inode."""
    writer, name = tempfile.mkstemp(prefix=".immutable-probe-", dir=directory)
    fd = None
    before = None
    try:
        os.write(writer, b"probe")
        os.fsync(writer)
        fd = v._safe_fd(Path(name), os.O_RDONLY)
        before = flags(fd)
        if before is None or not enable(fd):
            return False
        original = token(fd)
        try:
            other = os.open(name, os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW)
        except OSError as exc:
            if exc.errno not in (errno.EPERM, errno.EACCES, errno.EROFS):
                raise
        else:
            os.close(other)
            raise ValueError("Filesystem did not enforce archive immutable open")
        try:
            os.pwrite(writer, b"PROBE", 0)
        except OSError as exc:
            if exc.errno not in (errno.EPERM, errno.EACCES, errno.EROFS):
                raise
        else:
            raise ValueError("Filesystem did not enforce archive immutable write")
        set_flags(fd, before)
        os.pwrite(writer, b"PROBE", 0)
        os.fsync(writer)
        st=os.fstat(fd)
        os.utime(name,ns=(st.st_atime_ns,original[4]))
        if not enable(fd):
            return False
        if token(fd)==original:
            raise ValueError("Filesystem does not invalidate a re-sealed inode identity")
        return True
    finally:
        try:
            if fd is not None and before is not None:
                # Even a failing fsync after setting the flag must clean up
                # the disposable test inode, not leave it stuck immutable.
                current=flags(fd)
                if current is not None and current!=before:
                    set_flags(fd,before)
                    os.fsync(fd)
        finally:
            if fd is not None:
                os.close(fd)
            os.close(writer)
            os.unlink(name)
            journal.sync_directory(directory)


def _atomic(path, data):
    fd, tmp = tempfile.mkstemp(prefix=".integrity-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        journal.sync_directory(path.parent)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def _private(path, *, create=True):
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    st = path.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ValueError("Unsafe archive integrity state directory")
    return path


@dataclass(frozen=True)
class Result:
    segments: int
    reused: int
    bytes_read: int
    sealed: int
    next_scrub: float
    deadline: float
    generation: str


class StoreUnavailable(OSError):
    pass


class Archive:
    def __init__(self, base, directory, authority, key, inventory):
        self.base = Path(base)
        self.authority = authority
        self.directory = Path(directory)
        self.key = key
        self.inventory = dict(inventory)
        self.scope = ["archive-integrity-v1", authority, str(self.directory)]
        name = sha256(v.packed(self.scope)).hexdigest()
        self.parent = Path(base) / "archive-integrity-v1"
        self.state = self.parent / name

    def create(self):
        _private(self.parent)
        _private(self.state)

    def authenticate(self, value):
        return hmac.digest(self.key, v.packed([self.scope, value]), "sha256").hex()

    def read(self, name):
        try:
            with os.fdopen(v._safe_fd(self.state / name, os.O_RDONLY), "rb") as stream:
                content = stream.read(MAX_RECEIPT + 1)
            if len(content) > MAX_RECEIPT:
                return None
            value, tag = json.loads(content)
            if not isinstance(tag, str) or not hmac.compare_digest(tag, self.authenticate(value)):
                return None
            return value
        except (FileNotFoundError, ValueError, RecursionError, TypeError, OSError):
            return None

    def write(self, name, value):
        raw = v.packed([value, self.authenticate(value)])
        if len(raw) > MAX_RECEIPT:
            raise StoreUnavailable("Archive integrity receipt exceeds bounded budget")
        try:
            _atomic(self.state / name, raw)
        except OSError as exc:
            raise StoreUnavailable("Archive integrity store cannot commit") from exc

    def generation(self):
        # Missing marker is the initial generation; an unreadable/invalid
        # marker is never equivalent to missing. No unauthenticated reuse.
        _private(self.parent,create=False)
        _private(self.state,create=False)
        path = self.state / "failure"
        value = self.read("failure")
        if isinstance(value, str) and len(value) == 64:
            return value
        try:
            path.lstat()
        except FileNotFoundError:
            return ""
        raise ValueError("Archive integrity failure marker is invalid")

    def fail(self):
        # An independent generation cannot be overwritten by a concurrent
        # successful writer. The next scan must re-read the entire archive.
        self.create()
        try:
            self.write("failure", secrets.token_hex(32))
        except StoreUnavailable:
            # A known failure may not leave an admissible receipt behind.
            # Poison the generation even if atomic replacement ran out of
            # space; readers reject an empty marker rather than accept it.
            try:
                with os.fdopen(v._safe_fd(self.state/"failure",os.O_CREAT|os.O_WRONLY),"wb") as stream:
                    os.ftruncate(stream.fileno(),0)
                    os.fsync(stream.fileno())
            finally:
                (self.state / "receipt").unlink(missing_ok=True)
                journal.sync_directory(self.state)
            raise

    def policy_token(self):
        info=self.directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077:
            raise ValueError("Unsafe archive directory for immutable policy")
        # Requalify after a kernel or physical archive placement change;
        # a path string alone does not establish enforcement capability.
        return ["kernel-immutable-v1",os.uname().release,info.st_dev,info.st_ino]

    def enabled(self):
        try:
            _private(self.parent,create=False)
            _private(self.state,create=False)
            return self.read("policy") == self.policy_token()
        except (OSError,ValueError):
            return False

    @contextmanager
    def lock(self):
        self.create()
        fd = v._safe_fd(self.state / "lock", os.O_CREAT | os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
        finally:
            os.close(fd)

    def _scan(self, *, full, seal, cancel, observe, operation, store, paced, seal_context=None):
        started = time.time()
        generation = self.generation()
        previous = self.read("receipt") if store else None
        if (not isinstance(previous, dict) or previous.get("generation") != generation or
                not isinstance(previous.get("entries"), dict)):
            previous = {}
        allow_reuse = store and (seal or self.enabled())
        old = previous.get("entries", {}) if allow_reuse else {}
        entries = {}
        progress = v.Progress("Parquet startup segments", len(self.inventory)) if observe or operation else None
        reused = volume = sealed = 0
        earliest = started
        invalidated = False
        for file, info in self.inventory.items():
            began=time.monotonic()
            if cancel and cancel():
                raise InterruptedError("Archive scrub cancelled")
            if operation:
                operation.mark("readback")
            if not isinstance(file, str) or len(file) != 64 or any(c not in "0123456789abcdef" for c in file):
                raise ValueError("Invalid Parquet segment identity")
            path = self.directory / (file + ".parquet")
            with os.fdopen(v._safe_fd(path, os.O_RDONLY), "rb") as stream:
                fd = stream.fileno()
                if os.fstat(fd).st_size != info[0]:
                    raise ValueError("Parquet segment size differs")
                if seal:
                    enable(fd)
                current = token(fd) if allow_reuse else None
                saved = old.get(file)
                checked = None
                hit = (not full and current is not None and isinstance(saved, list) and len(saved) == 3
                        and saved[:2] == [list(info), current] and type(saved[2]) is int
                        and 0 <= time.time() - saved[2] <= MAX_AGE)
                if hit:
                    checked = saved[2]
                    reused += 1
                else:
                    # Before beginning physical work, make old receipts
                    # unadmissible even if the process dies on an I/O error.
                    if store and not invalidated:
                        self.write("receipt", {"generation": generation, "entries": {}})
                        invalidated = True
                    before = identity(os.fstat(fd))
                    if file_digest(stream, "sha256").hexdigest() != file:
                        raise ValueError("Parquet segment hash differs")
                    if before != identity(os.fstat(fd)) or (allow_reuse and current != token(fd)):
                        raise ValueError("Parquet segment changed during verification")
                    volume += info[0]
                    checked = int(time.time())
                if (identity(os.fstat(fd)) != identity(path.lstat()) or
                        (allow_reuse and token(fd) != current)):
                    raise ValueError("Parquet segment name changed during verification")
                if current is not None:
                    sealed += 1
                    entries[file] = [list(info), current, checked]
                earliest = min(earliest, checked)
            if operation:
                operation.batch(1, 0 if hit else info[0], 1)
            if progress:
                # Counts describe this actual check, not a retry or heartbeat.
                progress.advance(reused=int(hit), payload_bytes=0 if hit else info[0])
            if paced and not hit:
                until=began+info[0]/SCRUB_BYTES_PER_SECOND
                while time.monotonic()<until:
                    if cancel and cancel():
                        raise InterruptedError("Archive scrub cancelled")
                    time.sleep(min(.1,max(0,until-time.monotonic())))
        if cancel and cancel():
            raise InterruptedError("Archive scrub cancelled")
        if time.time()-earliest>MAX_AGE:
            raise ValueError("Archive integrity verification exceeded proof freshness limit")
        self.check_fence(generation)
        if store:
            if invalidated or not previous or set(entries) != set(old):
                self.write("receipt", {"generation": generation, "entries": entries})
            if seal and sealed == len(self.inventory):
                if seal_context!=self.policy_token():
                    raise ValueError("Archive immutable capability context changed")
                self.write("policy", seal_context)
            elif allow_reuse and not seal and not self.enabled():
                raise ValueError("Archive immutable policy changed during verification")
        # Fence AFTER publication as well: a failure concurrent with the
        # final atomic write must not be reported as successful admission.
        self.check_fence(generation)
        if progress:
            progress.emit()
        if observe or operation:
            v.report(f"Archive integrity · {reused:,} sealed proofs · {len(self.inventory)-reused:,} full hashes · {volume/(1<<20):,.1f} MiB read")
        # Runtime deadlines use monotonic time: a wall-clock correction may
        # invalidate persisted receipts, but cannot defer the running scrub.
        now, monotonic = time.time(), time.monotonic()
        age=max(0,now-earliest)
        return Result(len(self.inventory), reused, volume, sealed,
                      monotonic + max(0,SCRUB_INTERVAL-age), monotonic + max(0,MAX_AGE-age), generation)

    def check_fence(self, generation):
        if self.generation() != generation:
            raise ValueError("Archive integrity failure reported during verification")

    def scan(self, *, full=False, seal=False, cancel=None, observe=False, operation=None, paced=False):
        """Serialize receipt publication; a busy/unsafe store uses full reads.

        An actual integrity failure is never interpreted as a cache miss.
        """
        from contextlib import ExitStack
        # Failure fencing is independent of the disposable receipt cache.
        # Even a full-read cache fallback must obtain a valid generation.
        self.create()
        with ExitStack() as stack:
            try:
                stack.enter_context(self.lock())
            except (OSError, ValueError):
                if seal:
                    raise
                if observe:
                    v.report("Archive integrity store unavailable; using full hashes")
                try:
                    return self._scan(full=True, seal=False, cancel=cancel, observe=observe,
                                      operation=operation, store=False, paced=paced)
                except InterruptedError:
                    raise
                except (OSError, ValueError):
                    self.fail()
                    raise
            try:
                seal_context=None
                if seal:
                    # Requalification is explicit and offline. Revoke any old
                    # policy *before* probing so a failed enforcement test
                    # cannot be followed by reuse under an earlier policy.
                    self.write("policy","disabled")
                    seal_context=self.policy_token()
                    if not probe(self.directory):
                        raise RuntimeError("Archive filesystem or service privileges cannot enforce immutable files; full verification retained")
                return self._scan(full=full or seal, seal=seal, cancel=cancel,
                                  observe=observe, operation=operation, store=True, paced=paced,
                                  seal_context=seal_context)
            except InterruptedError:
                raise
            except StoreUnavailable:
                if seal:
                    raise
                if observe:
                    v.report("Archive integrity store cannot commit; using full hashes")
                try:
                    return self._scan(full=True, seal=False, cancel=cancel, observe=observe,
                                      operation=operation, store=False, paced=paced)
                except InterruptedError:
                    raise
                except (OSError, ValueError):
                    self.fail()
                    raise
            except (OSError, ValueError):
                self.fail()
                raise

    def publish(self, files):
        """Future offline publications inherit the explicit seal policy.

        Files are already verified, linked and fsynced; their SQL rows are
        still uncommitted. Missing capability leaves full-read fallback.
        """
        if not self.enabled():
            return
        for file, (_, size) in files.items():
            with os.fdopen(v._safe_fd(self.directory / (file+".parquet"), os.O_RDONLY), "rb") as stream:
                if os.fstat(stream.fileno()).st_size != size:
                    raise ValueError("Published Parquet segment size differs")
                enable(stream.fileno())
        journal.sync_directory(self.directory)

    def poll(self, admitted, cancelled):
        """Independent bounded worker. No SQL connection or model work."""
        # No prior cache generation after a full fallback: future health
        # checks still detect a failure marker on this authority.
        self.check_fence(admitted.generation)
        if time.monotonic() >= admitted.next_scrub:
            return self.scan(full=True, cancel=cancelled, observe=True, paced=True)
        return admitted


    def inventory_root(self):
        return sha256(v.packed(sorted(self.inventory.items()))).hexdigest()


class Monitor:
    """A killable separate process: a stuck media read cannot block drain.

    The child opens its own read-only authority for a scrub, and never
    inherits the director's DB connection or lock. A kernel-stuck child
    remains subject to its own native authority lock; the parent does
    not wait indefinitely or force an archive mutation.
    """
    def __init__(self, archive):
        self.archive=archive
        self.root=archive.inventory_root()
        self.key_hash=sha256(archive.key).hexdigest()
        self.child=None
        self.due=0
        self.began=0
        self.scrub_child=None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    @staticmethod
    def _close(child):
        if child is None:
            return
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=.5)
            except subprocess.TimeoutExpired:
                child.kill()
                try:
                    child.wait(timeout=.5)
                except subprocess.TimeoutExpired:
                    # Uninterruptible kernel I/O may delay even SIGKILL.
                    # The child retains its own native authority fencing.
                    pass
        if child.stdout is not None:
            child.stdout.close()

    def close(self):
        child,self.child=self.child,None
        scrub,self.scrub_child=self.scrub_child,None
        try:
            self._close(child)
        finally:
            self._close(scrub)

    def _launch(self, mode, generation):
        a=self.archive
        return subprocess.Popen([sys.executable,"-B","-S","-m","athena.archive_integrity",
            mode,str(a.base),str(a.directory),a.authority,self.root,self.key_hash,generation,
            str(os.getpid())],cwd=Path(__file__).resolve().parents[1],
            stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,start_new_session=True)

    @staticmethod
    def _result(child):
        raw,_=child.communicate(timeout=1)
        if child.returncode or len(raw)>4096:
            raise RuntimeError("Independent archive integrity check failed")
        return json.loads(raw)

    def tick(self, admitted):
        now=time.monotonic()
        if self.child is not None:
            if self.child.poll() is None:
                if now-self.began>60:
                    self.close()
                    raise RuntimeError("Archive integrity failure-marker check stalled")
            else:
                child,self.child=self.child,None
                if self._result(child)!={"generation":admitted.generation}:
                    raise ValueError("Archive integrity failure marker differs")
        if self.scrub_child is not None and self.scrub_child.poll() is not None:
            child,self.scrub_child=self.scrub_child,None
            result=Result(**self._result(child))
            if result.segments!=admitted.segments or result.generation!=admitted.generation:
                raise ValueError("Archive scrub result authority differs")
            admitted=result
        # Health checks remain independent even during a blocked full scrub.
        if self.child is None and now>=self.due:
            self.due=now+30
            self.began=now
            self.child=self._launch("check",admitted.generation)
        if self.scrub_child is None and now>=admitted.next_scrub:
            self.scrub_child=self._launch("scrub",admitted.generation)
        return admitted


def _worker(mode,base,directory,authority,root,key_hash,generation,parent):
    from . import cold_storage, ledger
    parent=int(parent)
    def cancelled():
        return os.getppid()!=parent
    with redirect_stdout(sys.stderr):
        if cancelled():
            raise InterruptedError("Archive monitor parent exited")
        if mode=="check":
            a=Archive(base,directory,authority,cold_storage.key_for(Path(directory)),{})
            if sha256(a.key).hexdigest()!=key_hash:
                raise ValueError("Archive integrity key changed")
            a.check_fence(generation)
            result={"generation":generation}
        elif mode=="scrub":
            with closing(ledger.connect(Path(base),read_only=True,timeout=2,statement_timeout=30)) as db:
                db.execute("BEGIN")
                if not db.cold_payloads or db.authority_id!=authority:
                    raise ValueError("Archive scrub authority changed")
                with closing(cold_storage.Reader(Path(base),db)) as reader:
                    a=reader.integrity()
                    if (str(a.directory)!=directory or a.inventory_root()!=root
                            or sha256(a.key).hexdigest()!=key_hash):
                        raise ValueError("Archive scrub inventory changed")
                    a.check_fence(generation)
                    # The session-level native authority lock (and local
                    # authority flock) outlive this read-only snapshot. Do
                    # not pin MVCC vacuum during a potentially long scrub.
                    db.rollback()
                    result=asdict(a.scan(full=True,cancel=cancelled,observe=True,paced=True))
                    if db.raw.execute("SELECT authority_id FROM athena_native_manifest").fetchone()[0]!=authority:
                        raise ValueError("Archive scrub authority changed during readback")
        else:
            raise ValueError("Unknown archive integrity operation")
    if cancelled():
        raise InterruptedError("Archive monitor parent exited")
    print(json.dumps(result),flush=True)


if __name__=="__main__":
    _worker(*sys.argv[1:])
