"""One canonical state store. Worktrees are reserved by Git, never force-moved."""
import fcntl
import json
import os
from contextlib import ExitStack, contextmanager
from pathlib import Path
import re
import secrets
import shlex
import stat
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PORTFOLIO = json.loads(Path(__file__).with_name("portfolio.json").read_bytes())


for source in ("LAB-001", "FRA-01", "LAB-003"):
    PORTFOLIO["INV-" + source] = dict(
        name="Row alignment · " + PORTFOLIO[source]["name"],
        branch="investigation/row-alignment-" + source.lower(),
        programme="Row alignment and suffix boundaries", mode="eligible", source=source)


SIDE = dict(name="ATHENA improvement lab", mode="eligible", branch="improvement/athena")


def branch_spec(lab):
    if lab == "ATHENA-META":
        return dict(name="Institutional research", mode="eligible", branch="improvement/athena-meta")
    if lab == "EXTRACTION":
        return dict(name="Relationship extraction lab", mode="eligible", branch="research/athena-extraction")
    if lab.startswith("FIELD-"):
        from . import fieldwork
        return fieldwork.spec(lab)
    return SIDE if lab == "ATHENA" else PORTFOLIO[lab]


def portfolio(db):
    """Keep commissioned fields specific to their ledger, including paused labs."""
    fields = {lab: branch_spec(lab) for lab, in db.execute(
        "SELECT lab FROM labs WHERE lab GLOB 'FIELD-*' ORDER BY lab")}
    return PORTFOLIO | fields


def command(cwd, *args):
    p = subprocess.run(args, cwd=cwd, env={**os.environ, "NO_COLOR": "1"},
                       text=True, capture_output=True, timeout=60, check=False)
    if p.returncode:
        raise RuntimeError(f"{args[0]} failed: {(p.stderr or p.stdout).strip()[:800]}")
    return p.stdout.strip()


def git(cwd, *args):
    return command(cwd, "git", *args)


def guard(cwd):
    for key in ("bash.enabled", "bash.gitGuard"):
        if command(cwd, "omp", "config", "get", key) != "true":
            raise RuntimeError(f"OMP {key} must be true")


def private(parent, name):
    path = parent / name
    if path.is_symlink():
        raise ValueError(f"refusing linked directory {path}")
    path.mkdir(mode=0o700, exist_ok=True)
    if path.resolve().parent != parent.resolve():
        raise ValueError("path leaves owned workspace")
    return path


def home(root=ROOT):
    # All linked worktrees share one durable director and its lock.
    first = git(root, "worktree", "list", "--porcelain", "-z").split("\0", 1)[0]
    canonical = Path(first.removeprefix("worktree ")).resolve(strict=True)
    return private(private(canonical, ".runtime"), "athena")


@contextmanager
def exclusive(base, name="director", wait=False):
    with (base / (name + ".lock")).open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError as exc:
            raise RuntimeError(f"{name} already active") from exc
        yield lock


@contextmanager
def admitted_owner(base, name, *, inherited=False):
    """Serialize independent runtime admission with installer transitions.

    Managed children inherit admission from the launcher or dashboard that
    already owns its outer lock. Never acquire installation while holding an
    inner lock; it could be waiting for that inner owner's graceful exit.
    """
    with ExitStack() as stack:
        if inherited:
            lock = stack.enter_context(exclusive(base, name))
        else:
            with exclusive(base, "installation"):
                # An installed CLI may have been resolved before a concurrent
                # upgrade and suspended until afterwards. Validate its epoch
                # while holding the lock preventing a new selection.
                if ROOT.parent == base / "versions" and re.fullmatch(r"[0-9a-f]{40}", ROOT.name):
                    selected = Path.home() / ".local" / "bin" / "athena"
                    if not selected.is_symlink() or selected.resolve() != ROOT / "athena-install":
                        raise RuntimeError("Installed runtime is no longer selected; retry with athena")
                lock = stack.enter_context(exclusive(base, name))
        yield lock


def dashboard_owner(base, managed=False):
    return admitted_owner(base, "dashboard", inherited=managed)


def active(base):
    try:
        with exclusive(base):
            return False
    except RuntimeError:
        return True


_REVISION = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")


def _assignment(base, lab):
    """A missing record means the original branch, never an arbitrary run ref."""
    source = branch_spec(lab)["branch"]
    if base.is_symlink():
        raise ValueError("refusing linked runtime")
    try:
        fd = os.open(base / f"assignment-{lab}.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return source, None
    except OSError as exc:
        raise ValueError(f"{lab} cannot read branch assignment") from exc
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 1024
                or info.st_uid != os.getuid() or info.st_mode & 0o022):
            raise ValueError(f"{lab} unsafe branch assignment")
        data = json.loads(os.read(fd, 1024))
    finally:
        os.close(fd)
    if (not isinstance(data, dict) or data.get("source") != source or data.get("lab") != lab
            or not isinstance(data.get("branch"), str) or not isinstance(data.get("revision"), str)
            or not re.fullmatch(rf"athena/run-{re.escape(lab.lower())}-[0-9a-f]{{16}}", data["branch"])
            or not _REVISION.fullmatch(data["revision"])):
        raise ValueError(f"{lab} invalid branch assignment")
    return data["branch"], data["revision"]


def assigned_branch(base, lab):
    return _assignment(base, lab)[0]


def _reserve(base, lab, branch, revision):
    # Record intent before Git starts, so a crash after checkout is recoverable.
    # Publish without replacing an existing reservation, even during a race.
    record = dict(lab=lab, source=branch_spec(lab)["branch"], branch=branch, revision=revision)
    with tempfile.NamedTemporaryFile(dir=base) as stage:
        stage.write(json.dumps(record).encode())
        stage.flush()
        os.fsync(stage.fileno())
        os.link(stage.name, base / f"assignment-{lab}.json")


def check_tree(tree, lab, root=ROOT):
    marker = tree / ".git"
    if (tree.name != lab or tree.parent.is_symlink() or tree.is_symlink()
            or marker.is_symlink() or not marker.is_file()):
        raise ValueError(f"{lab} needs an owned linked worktree")
    branch, pin = _assignment(tree.parent.parent, lab)
    shared = ("rev-parse", "--path-format=absolute", "--git-common-dir")
    if git(tree, *shared) != git(root, *shared):
        raise ValueError("different repository")
    if git(tree, "symbolic-ref", "HEAD") != "refs/heads/" + branch:
        raise ValueError(f"{lab} branch changed")
    if git(tree, "status", "--porcelain", "--untracked-files=normal"):
        raise ValueError(f"{lab} worktree has uncommitted changes")
    revision = git(tree, "rev-parse", "HEAD")
    if pin and revision != pin:
        raise ValueError(f"{lab} assigned revision changed")
    return revision


def prepare(base, lab, root=ROOT):
    spec = branch_spec(lab)
    if spec["mode"] not in ("active", "eligible") and not (lab in ("LAB-004","LAB-005") and spec["mode"]=="active technical research"):
        raise ValueError(f"{lab} is {spec['mode']}")
    branch, pin = _assignment(base, lab)
    tree = private(base, "trees") / lab
    if not tree.exists() and not tree.is_symlink():
        refs = git(root, "for-each-ref", "--format=%(refname)").splitlines()
        # NUL fields keep paths and lock reasons distinct from branch names.
        # A prunable checkout is still a reservation. Never enter or prune it.
        fields = git(root, "worktree", "list", "--porcelain", "-z").split("\0")
        reserve = not pin and "branch refs/heads/" + branch in fields
        if reserve:
            pin = git(root, "show-ref", "--verify", "--hash", "refs/heads/" + branch)
            if not _REVISION.fullmatch(pin):
                raise ValueError(f"{lab} invalid local branch revision")
            branch = f"athena/run-{lab.lower()}-{secrets.token_hex(8)}"
        if pin:
            if "refs/heads/" + branch in refs or "branch refs/heads/" + branch in fields:
                raise ValueError(f"{lab} private branch already reserved without its worktree")
            args = ["worktree", "add", "--no-track", "-b", branch, str(tree), pin]
        elif "refs/heads/" + branch in refs:
            args = ["worktree", "add", str(tree), branch]
        else:
            remote = "refs/remotes/origin/" + branch
            if spec.get("existing") and remote not in refs:
                raise ValueError(f"fetch origin {branch} before starting {lab}")
            installed = root.parent.name == "versions" and root.parent.parent == base
            start = remote if remote in refs else (root.name if installed else "HEAD")
            args = ["worktree", "add", "--no-track", "-b", branch, str(tree), start]
        guard(root)
        if reserve:
            _reserve(base, lab, branch, pin)
        command(root, "omp", "bash", "-c", shlex.join(["git", *args]))
    return tree, check_tree(tree, lab, root)
