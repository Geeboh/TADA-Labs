"""One canonical state store. Worktrees are reserved by Git, never force-moved."""
import fcntl
import json
import os
from contextlib import contextmanager
from pathlib import Path
import shlex
import subprocess

ROOT = Path(__file__).resolve().parents[1]
PORTFOLIO = json.loads(Path(__file__).with_name("portfolio.json").read_bytes())


for source in ("LAB-001", "FRA-01", "LAB-003"):
    PORTFOLIO["INV-" + source] = dict(
        name="Row alignment · " + PORTFOLIO[source]["name"],
        branch="investigation/row-alignment-" + source.lower(),
        programme="Row alignment and suffix boundaries", mode="eligible", source=source)


SIDE = dict(name="ATHENA improvement lab", mode="eligible", branch="improvement/athena")


def branch_spec(lab):
    return SIDE if lab == "ATHENA" else PORTFOLIO[lab]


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


def active(base):
    try:
        with exclusive(base):
            return False
    except RuntimeError:
        return True


def check_tree(tree, lab, root=ROOT):
    if tree.is_symlink() or not (tree / ".git").is_file():
        raise ValueError(f"{lab} needs an owned linked worktree")
    shared = ("rev-parse", "--path-format=absolute", "--git-common-dir")
    if git(tree, *shared) != git(root, *shared):
        raise ValueError("different repository")
    if git(tree, "symbolic-ref", "HEAD") != "refs/heads/" + branch_spec(lab)["branch"]:
        raise ValueError(f"{lab} branch changed")
    if git(tree, "status", "--porcelain", "--untracked-files=normal"):
        raise ValueError(f"{lab} worktree has uncommitted changes")
    return git(tree, "rev-parse", "HEAD")


def prepare(base, lab, root=ROOT):
    spec = branch_spec(lab)
    if spec["mode"] not in ("active", "eligible"):
        raise ValueError(f"{lab} is {spec['mode']}")
    tree = private(base, "trees") / lab
    if not tree.exists() and not tree.is_symlink():
        branch = spec["branch"]
        refs = git(root, "for-each-ref", "--format=%(refname)").splitlines()
        if "refs/heads/" + branch in refs:
            args = ["worktree", "add", str(tree), branch]
        else:
            remote = "refs/remotes/origin/" + branch
            if spec.get("existing") and remote not in refs:
                raise ValueError(f"fetch origin {branch} before starting {lab}")
            installed = root.parent.name == "versions" and root.parent.parent == base
            start = remote if remote in refs else (root.name if installed else "HEAD")
            args = ["worktree", "add", "--no-track", "-b", branch, str(tree), start]
        guard(root)
        command(root, "omp", "bash", "-c", shlex.join(["git", *args]))
    return tree, check_tree(tree, lab, root)
