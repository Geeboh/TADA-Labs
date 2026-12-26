"""Find a tested main revision without changing the running version or any worktree."""
from http.client import HTTPException
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.request import urlopen

from . import pages, workspace as w

REPOSITORY = "Geeboh/TADA-Labs"
WORKFLOW = "offline-lab-tests.yml"
REMOTE = "refs/remotes/origin/main"
SHA = re.compile("[0-9a-f]{40}")
# A methods round could be admitted during staging. Keep both engines stable
# throughout an unattended handover, even on a newly created ledger.
PINNED = {"athena/" + name + ".py" for name in (
    "science", "mechanism", "research", "methods", "interventions", "synthesis", "method_checks", "fieldwork")}


def passed(head):
    url = (f"https://api.github.com/repos/{REPOSITORY}/actions/workflows/{WORKFLOW}/runs"
           f"?branch=main&event=push&head_sha={head}&per_page=1")
    with urlopen(url, timeout=15) as response:
        if response.status != 200 or response.url != url:
            raise ValueError("unexpected GitHub Actions response")
        data = json.loads(response.read(1_048_577))
    runs = data.get("workflow_runs") if isinstance(data, dict) else None
    if not isinstance(runs, list) or len(runs) != 1 or not isinstance(runs[0], dict):
        return False
    run = runs[0]
    if type(run.get("id")) is not int or run["id"] <= 0:
        return False
    for key in ("repository", "head_repository"):
        repo = run.get(key)
        if not isinstance(repo, dict) or repo.get("id") != 1506504000 or repo.get("full_name") != REPOSITORY:
            return False
    expected = dict(workflow_id=465627782, path=f".github/workflows/{WORKFLOW}",
                    event="push", head_branch="main", head_sha=head,
                    status="completed", conclusion="success")
    return all(run.get(key) == value for key, value in expected.items())


def candidate(root: Path, current: str) -> str | None:
    if not SHA.fullmatch(current):
        raise ValueError("expected a full installed commit SHA")
    try:
        # A managed launcher runs inside .runtime/athena/versions/<sha>.
        root = Path(w.git(root, "rev-parse", "--show-toplevel"))
        pages.destination(root)
        pages.guarded(root, "fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head",
                      "origin", "refs/heads/main:" + REMOTE)
        head = w.git(root, "rev-parse", "--verify", REMOTE + "^{commit}")
        if not SHA.fullmatch(head):
            raise ValueError("invalid origin/main commit")
        if head == current or w.git(root, "merge-base", current, head) != current:
            return None
        changes = w.git(root, "diff", "--no-ext-diff", "--no-textconv", "--no-renames",
                        "--name-only", "-z", current, head, "--", "athena", "athena-install")
        if not changes or PINNED.intersection(changes.split("\0")):
            return None
        return head if passed(head) else None
    except (OSError, HTTPException, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        raise RuntimeError("ATHENA update check unavailable") from exc


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 -B -S -m athena.updates FULL_CURRENT_SHA")
    try:
        print(candidate(w.ROOT, sys.argv[1]) or "")
    except (RuntimeError, ValueError) as exc:
        sys.exit(str(exc))
