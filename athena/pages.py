"""Publish a narrow static projection on the existing GitHub Pages branch."""
from contextlib import closing, contextmanager
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import time

from . import bulletin, publications, workspace as w, instrument

INTERVAL = 15 * 60
URL = "https://geeboh.github.io/TADA-Labs/"
REF = "refs/heads/gh-pages"
REMOTE = "refs/remotes/origin/gh-pages"
BEGIN, END = b"<!-- ATHENA start -->", b"<!-- ATHENA end -->"
REVIEW = "athena/reviewed/"
DRAFT = "athena/preliminary/"
STUDIES = "athena/studies/"
SCHEMA = """
CREATE TABLE IF NOT EXISTS publication_session (
    id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER);
CREATE TABLE IF NOT EXISTS publication (
    id INTEGER PRIMARY KEY CHECK(id=1), checked REAL, published REAL, revision TEXT, status TEXT);
INSERT OR IGNORE INTO publication VALUES(1,0,NULL,NULL,'Awaiting first check');
"""


def record_session(db, continuous):
    db.execute("INSERT OR REPLACE INTO publication_session VALUES(1,?)",
               (continuous and os.getenv("ATHENA_PAGES") != "off",))


def status(db, base=None):
    enabled = os.getenv("ATHENA_PAGES") != "off"
    if base is not None and w.active(base):
        session = db.execute("SELECT enabled FROM publication_session").fetchone()
        if session is not None:
            enabled = bool(session[0])
    return dict(db.execute("SELECT checked,published,revision,status FROM publication").fetchone(),
                url=URL, interval=INTERVAL, enabled=enabled)


def due(db):
    state = status(db)
    return state["enabled"] and time.time() >= state["checked"] + INTERVAL


def link(source, stamp, reviewed, preliminary=0, studies=0):
    """Keep the original FRA-01 controls, links, evidence and markup intact."""
    if source.count(BEGIN) != source.count(END) or source.count(BEGIN) > 1:
        raise ValueError("invalid publication markers")
    if BEGIN in source:
        left, _, rest = source.partition(BEGIN)
        _, sep, right = rest.partition(END)
        if not sep:
            raise ValueError("invalid publication markers")
        source = left + right
    anchor = b'<p class="lede">'
    if source.count(anchor) != 1 or b"</p>" not in source.split(anchor)[1]:
        raise ValueError("unknown library layout")
    split = source.index(b"</p>", source.index(anchor)) + 4
    label = "finding" if preliminary == 1 else "findings"
    nav = (f'<nav class="row" style="margin:0 0 18px" aria-label="ATHENA research">'
           f'<a href="athena/index.html"><b>ATHENA activity →</b></a>'
           f'<a href="athena/preliminary/index.html">{preliminary} preliminary {label} →</a>'
           f'<a href="athena/reviewed/index.html">{reviewed} reviewed trials →</a>'
           f'<a href="athena/studies/index.html">{studies} preliminary structural studies →</a>'
           f'<small>Updated {stamp[:10]} {stamp[11:16]} UTC</small></nav>').encode()
    return source[:split] + BEGIN + nav + END + source[split:]


def edition(db, prior, now):
    """An unchanged edition retains its timestamp, so idle checks create no commits."""
    stats = bulletin.snapshot(db)
    previous = {k.removeprefix(REVIEW): v for k, v in prior.items() if k.startswith(REVIEW)}
    files = publications.export(db, previous)
    accepted = {r["id"] for r in json.loads(files["register.json"])["records"]}
    count = len(accepted)
    rolling = publications.preliminary(db, accepted)
    preliminary = len(json.loads(rolling["register.json"])["records"])
    from . import discoveries, discovery_frontier
    study_files=discoveries.public_studies(discovery_frontier.library_findings(db))
    studies=len(json.loads(study_files["register.json"])["study_findings"])
    output = {REVIEW + k: v for k, v in files.items()}
    output.update({STUDIES + k: v for k, v in study_files.items()})
    output.update({DRAFT + k: v for k, v in rolling.items()})
    if not set(previous) <= files.keys():
        raise ValueError("publication would drop prior reviewed files")

    def build(stamp):
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", stamp):
            raise ValueError("invalid publication date")
        record = dict(updated=stamp, reviewed=count, preliminary=preliminary, structural_studies=studies, activity=stats)
        return {**output, "athena/activity.json": (json.dumps(record, sort_keys=True) + "\n").encode(),
                "athena/index.html": bulletin.render(stats, stamp, count, preliminary, studies),
                **{key: link(prior[key], stamp, count, preliminary, studies) for key in ("index.html", "research.html")}}

    if "athena/activity.json" in prior:
        last = build(json.loads(prior["athena/activity.json"])["updated"])
        if all(prior.get(k) == v for k, v in last.items()):
            return last
    return build(now)


def destination(root):
    # Verify both configured endpoints, including pushurl and Git URL rewrites.
    for option in ([], ["--push"]):
        url = w.git(root, "remote", "get-url", *option, "--all", "origin")
        if not re.fullmatch(r"(?:https://github[.]com/|git@github[.]com:|ssh://git@github[.]com/)"
                            r"Geeboh/TADA-Labs(?:[.]git)?/?", url, re.I):
            raise ValueError("expected the Geeboh/TADA-Labs origin")


def guarded(root, *args):
    w.guard(root)
    command = shlex.join(["git", *args])
    return w.command(root, "env", "GIT_TERMINAL_PROMPT=0", "GCM_INTERACTIVE=never",
                     "SSH_ASKPASS_REQUIRE=never", "GIT_SSH_COMMAND=ssh -o BatchMode=yes",
                     "omp", "bash", "-c", command)


@contextmanager
def checkout(base, parent):
    # An isolated, disposable worktree. Never change a user's branch or restore over edits.
    stage = Path(tempfile.mkdtemp(dir=base, prefix="pages-"))
    tree = stage / "edition"
    guarded(w.ROOT, "worktree", "add", "--detach", str(tree), parent)
    try:
        if w.git(tree, "rev-parse", "HEAD") != parent or w.git(tree, "status", "--porcelain"):
            raise ValueError("unexpected publication worktree")
        yield tree
    finally:
        # Without --force a dirty or externally changed tree is retained for inspection.
        guarded(w.ROOT, "worktree", "remove", str(tree))
        stage.rmdir()


def owned(key):
    return key in ("index.html", "research.html", "athena/index.html", "athena/activity.json") or bool(
        re.fullmatch(r"athena/(?:reviewed|preliminary|studies)/(?:index[.]html|register[.]json|q-[a-f0-9]{20}[.]html)", key))


def read(tree):
    if not (tree / ".nojekyll").is_file():
        raise ValueError("missing static site marker")
    prior = {}
    for path in tree.rglob("*"):
        key = path.relative_to(tree).as_posix()
        if path.is_symlink():
            raise ValueError("symlink on public branch")
        if path.is_file() and owned(key):
            prior[key] = path.read_bytes()
    return prior


def commit(tree, parent, prior, files):
    # A rejection, promotion or a more recent example retires its draft. Limit
    # deletions to generated question pages, and verify removals in the commit.
    retired = {k for k in prior.keys() - files.keys() if k.startswith((DRAFT,STUDIES))}
    if any(not re.fullmatch(r"athena/(?:preliminary|studies)/q-[a-f0-9]{20}[.]html", k)
           or publications.PRELIMINARY not in prior[k] for k in retired):
        raise ValueError("unexpected preliminary file")
    changes = sorted(retired | {k for k, v in files.items() if prior.get(k) != v})
    if not changes:
        return parent
    if not all(owned(k) for k in changes):
        raise ValueError("unexpected publication path")
    for key in changes:
        path = tree / key
        if key in retired:
            if path.is_symlink() or path.read_bytes() != prior[key]:
                raise ValueError("preliminary file changed")
            path.unlink()
            continue
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(files[key])
    guarded(tree, "add", "--", *changes)
    guarded(tree, "-c", "user.name=ATHENA Documentation", "-c", "user.email=athena@tada-labs.invalid",
            "commit", "-m", "Refresh ATHENA activity, preliminary findings and reviewed trials")
    head = w.git(tree, "rev-parse", "HEAD")
    # Check the actual commit, including any effects of local hooks or Git filters.
    if (w.git(tree, "show", "-s", "--format=%P", head) != parent or
            sorted(w.git(tree, "diff", "--no-renames", "--name-only", parent, head).splitlines()) != changes):
        raise ValueError("unexpected publication change")
    for key in changes:
        if key in retired:
            if w.git(tree, "ls-tree", head, "--", key):
                raise ValueError("retired preliminary page still present")
            continue
        blob = subprocess.check_output(["git", "show", f"{head}:{key}"], cwd=tree, timeout=30)
        if blob != files[key] or not w.git(tree, "ls-tree", head, "--", key).startswith("100644 blob "):
            raise ValueError("publication bytes differ")
    return head


def send(db, base):
    destination(w.ROOT)
    guarded(w.ROOT, "fetch", "--no-tags", "origin", REF + ":" + REMOTE)
    parent = w.git(w.ROOT, "rev-parse", REMOTE)
    with checkout(base, parent) as tree:
        prior = read(tree)
        with db:
            db.execute("BEGIN")
            files = edition(db, prior, datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
        head = commit(tree, parent, prior, files)
        if head != parent:
            destination(tree)
            guarded(tree, "push", "--no-follow-tags", "origin", head + ":" + REF)
        return head, head != parent


@instrument.measured("Pages publication")
def refresh(base):
    """Publication failure never becomes a research failure or prompts an operator."""
    from . import ledger, reflection
    with w.exclusive(base, "publisher"), closing(ledger.connect(base)) as db:
        try:
            with db:
                db.execute("UPDATE publication SET checked=?,status='Checking public edition'", (time.time(),))
            head, changed = send(db, base)
            message = "Pushed to gh-pages" if changed else "Public branch current"
            with db:
                db.execute("""UPDATE publication SET revision=?,status=?,
                    published=CASE WHEN ? THEN ? ELSE published END""", (head, message, changed, time.time()))
                reflection.success(db, "Publication", "")
                if changed:
                    ledger.event(db, f"Documentation · {message} · {head[:12]}")
            return True
        except Exception as exc:
            # Avoid echoing Git credentials, remote text or local paths into logs.
            message = f"Publication deferred ({type(exc).__name__}). Check origin, GitGuard, access and edition."
            with db:
                db.execute("UPDATE publication SET status=? ", (message,))
                ledger.event(db, message)
                reflection.operational(db, "Publication", message)
            return False
