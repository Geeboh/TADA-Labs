"""Publish a single independently reviewed policy revision through the normal PR gates."""
import json
import re
import subprocess

from . import pages, updates, workspace as w

_REPO = updates.REPOSITORY
_POLICY = "athena/operating_policy.py"
_TITLE = "ATHENA engineering · Improve operational recovery"
_BODY = ("Scoped change to the operating policy. Reproduction, alternative comparison, "
         "independent verification and source review completed before submission. "
         "Activation requires the main branch regression suite and managed update checks.")


def _api(root, endpoint, method="GET", **fields):
    # Never infer the destination from GH_REPO, the worktree or a fork.
    route = "graphql" if endpoint == "graphql" else f"repos/{_REPO}/{endpoint}"
    args = ["env", "GH_PROMPT_DISABLED=1", "GH_NO_UPDATE_NOTIFIER=1",
            "gh", "api", "--hostname", "github.com", "--method", method, route]
    for name, value in fields.items():
        args.extend(["-f", f"{name}={value}"])
    if method != "GET" and endpoint != "graphql":
        w.guard(root)
    return json.loads(w.command(root, *args))


def _repo(data):
    return data["id"] == 1506504000 and data["full_name"] == _REPO


def _scope(tree, base, head):
    path = w.git(tree, "diff", "--no-ext-diff", "--no-textconv", "--no-renames",
                 "--name-only", base, head)
    from . import engineering_diagnosis as diagnosis
    if path != _POLICY and path not in diagnosis._TARGETS:
        return False
    if not w.git(tree, "ls-tree", head, "--", path).startswith("100644 blob "):
        return False
    # Verify the actual blobs, including whitespace and local filter effects.
    def blob(revision):
        return subprocess.check_output(["git", "cat-file", "blob", revision + ":" + path],
                                       cwd=tree, timeout=30)
    source = blob(head).decode("utf8")
    if path==_POLICY:
        from . import engineering_forge as forge
        return any(forge.validate(kind,source) for kind in forge.STRATEGIES)
    return diagnosis.validate(path,source)


def _local(root, tree, base, head, branch):
    pages.destination(root)
    pages.destination(tree)
    common = ("rev-parse", "--path-format=absolute", "--git-common-dir")
    return (not tree.is_symlink() and w.git(tree, *common) == w.git(root, *common)
            and w.git(tree, "rev-parse", "--show-toplevel") == str(tree.resolve())
            and w.git(tree, "symbolic-ref", "HEAD") == "refs/heads/" + branch
            and w.git(tree, "rev-parse", "HEAD") == head
            and not w.git(tree, "status", "--porcelain", "--untracked-files=normal")
            and w.git(tree, "show", "-s", "--format=%P", head) == base
            and _scope(tree, base, head))


def _matches(pull, branch, head, pr):
    source, target = pull["head"], pull["base"]
    return (pull["number"] == pr and _repo(source["repo"]) and _repo(target["repo"])
            and target["ref"] == "main" and source["ref"] == branch and source["sha"] == head
            and pull["commits"] == 1 and pull["changed_files"] == 1)


def _approved(root, pr, head):
    query = '''
        { repository(owner:"Geeboh",name:"TADA-Labs") {
            pullRequest(number:%d) {
                headRefOid reviewDecision
                reviewThreads(first:100) { pageInfo { hasNextPage } nodes { isResolved } }
                latestOpinionatedReviews(first:100) { pageInfo { hasNextPage } nodes { state } }
            }
        } }''' % pr
    result = _api(root, "graphql", "POST", query=query)
    review = result["data"]["repository"]["pullRequest"]
    threads, opinions = review["reviewThreads"], review["latestOpinionatedReviews"]
    return (not result.get("errors") and review["headRefOid"] == head
            and review["reviewDecision"] in (None, "APPROVED")
            and threads["pageInfo"]["hasNextPage"] is False
            and opinions["pageInfo"]["hasNextPage"] is False
            and all(t["isResolved"] is True for t in threads["nodes"])
            and all(r["state"] != "CHANGES_REQUESTED" for r in opinions["nodes"]))


def _checks(root, branch, head):
    runs = _api(root, f"actions/workflows/{updates.WORKFLOW}/runs",
                head_sha=head, event="pull_request", per_page="1")["workflow_runs"]
    if not runs:
        return "pending"
    run, = runs
    if not (run["workflow_id"] == 465627782 and run["path"] == ".github/workflows/" + updates.WORKFLOW
            and _repo(run["repository"]) and _repo(run["head_repository"])
            and run["event"] == "pull_request" and run["head_sha"] == head
            and run["head_branch"] == branch):
        return "failed"
    if run["status"] != "completed":
        return "pending"
    return "passed" if run["conclusion"] == "success" else "failed"


def _result(stage, detail, pr=0, merged=""):
    return dict(stage=stage, detail=detail, pr=pr, merged=merged)


def _confirm(root, base, head, pr, merged):
    if not updates.SHA.fullmatch(merged):
        return _result("held", "Missing merge revision.", pr)
    commit = _api(root, "git/commits/" + merged)
    if (commit["sha"] != merged or [x["sha"] for x in commit["parents"]] != [base]
            or commit["tree"]["sha"] != w.git(root, "rev-parse", head+"^{tree}")):
        return _result("held", "Merge ancestry or contents changed. Review required.", pr)
    return _result("merged", "Squash verified. Awaiting main CI and the managed updater.", pr, merged)


def _advance(root, tree, base, head, branch, pr, approved):
    if (not updates.SHA.fullmatch(base) or not updates.SHA.fullmatch(head) or approved != head
            or not re.fullmatch(r"engineering/[0-9a-f]{16}/[0-9]+", branch)
            or type(pr) is not int or pr < 0 or not _local(root, tree, base, head, branch)):
        return _result("held", "Policy scope, worktree or independent review mismatch.")
    # Reconcile ambiguous POST/PUT outcomes before issuing any new write.
    if not pr:
        existing = _api(root, "pulls", state="all", head="Geeboh:"+branch, base="main")
        if len(existing) > 1:
            return _result("held", "Ambiguous engineering branch history.")
        if existing:
            pr = existing[0]["number"]
        else:
            if _api(root, "git/ref/heads/main")["object"]["sha"] != base:
                return _result("held", "Main changed. Rebuild and review from the new base.")
            refs = _api(root, "git/matching-refs/heads/" + branch)
            if any(r["ref"] == "refs/heads/"+branch and r["object"]["sha"] != head for r in refs):
                return _result("held", "Remote engineering branch already occupied.")
            pages.guarded(tree, "push", "--no-follow-tags", "--recurse-submodules=no",
                          "origin", head + ":refs/heads/" + branch)
            created = _api(root, "pulls", "POST", title=_TITLE, head=branch, base="main",
                           body=_BODY + " Independently reviewed revision " + head + ".")
            pr = created["number"]
    if type(pr) is not int or pr <= 0:
        return _result("held", "Unexpected pull request.")
    path = f"pulls/{pr}"
    pull = _api(root, path)
    if not _matches(pull, branch, head, pr):
        return _result("held", "Pull request identity or scope changed.", pr)
    if pull["merged"] is True:
        return _confirm(root, base, head, pr, pull["merge_commit_sha"])
    if pull["state"] != "open" or pull["draft"] is not False or pull["base"]["sha"] != base:
        return _result("held", "Pull request closed, draft or superseded.", pr)
    checks = _checks(root, branch, head)
    if checks == "failed":
        return _result("held", "Regression suite failed or did not match the reviewed revision.", pr)
    if checks == "pending":
        return _result("published", "Awaiting offline regression checks.", pr)
    if not _approved(root, pr, head):
        return _result("published", "Waiting for review decisions and resolved discussions.", pr)
    # Re-read volatile state and pin the merge request itself to the reviewed SHA.
    current = _api(root, path)
    if (not _matches(current, branch, head, pr) or current["base"]["sha"] != base
            or _api(root, "git/ref/heads/main")["object"]["sha"] != base):
        return _result("held", "Pull request changed during qualification.", pr)
    if (current["state"] != "open" or current["draft"] is not False or current["mergeable"] is not True
            or current["mergeable_state"] != "clean"):
        return _result("published", "Waiting for a clean, mergeable pull request.", pr)
    result = _api(root, path+"/merge", "PUT", sha=head, merge_method="squash",
                  commit_title=f"{_TITLE} (#{pr})", commit_message=_BODY)
    if result["merged"] is not True:
        return _result("published", "Merge deferred. Recheck the pull request.", pr)
    return _confirm(root, base, head, pr, result["sha"])


def advance(root, tree, base, head, branch, pr, approved):
    """Retry transient failures without passing CLI output or credentials to the dashboard."""
    try:
        return _advance(root, tree, base, head, branch, pr, approved)
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError(f"Engineering release deferred ({type(exc).__name__}). "
                           "Check origin, GitGuard, GitHub CLI access and service availability.") from None
