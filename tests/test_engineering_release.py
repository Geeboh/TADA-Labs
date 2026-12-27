"""No Git writes or requests. Exercise the guarded release adapter end to end."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from athena import engineering_release as release

BASE, HEAD, MERGED, TREE = (ch * 40 for ch in "abcd")
BRANCH = "engineering/0123456789abcdef/1"
ROOT = Path("/checkout")
WORK = ROOT / "test-tree"
REPO = dict(id=1506504000, full_name="Geeboh/TADA-Labs")


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.remote = []
        self.events = []
        self.run = dict(head_sha=HEAD, head_branch=BRANCH, workflow_id=465627782, event="pull_request",
                        path=".github/workflows/offline-lab-tests.yml", repository=REPO, head_repository=REPO,
                        status="completed", conclusion="success")
        self.pull = dict(number=23, commits=1, changed_files=1, merged=False, draft=False, state="open",
                         mergeable=True, mergeable_state="clean", head=dict(repo=REPO, ref=BRANCH, sha=HEAD),
                         base=dict(repo=REPO, ref="main", sha=BASE))
        self.review = dict(headRefOid=HEAD, reviewDecision=None, reviewThreads=dict(
            pageInfo=dict(hasNextPage=False), nodes=[]), latestOpinionatedReviews=dict(
                pageInfo=dict(hasNextPage=False), nodes=[]))
        self.commit = dict(sha=MERGED, parents=[dict(sha=BASE)], tree=dict(sha=TREE))
        self.origin = "https://github.com/Geeboh/TADA-Labs.git"
        self.guard = "true"
        self.changed = release._POLICY
        self.existing = []
        self.refs = []
        self.tip = BASE
        self.enterContext(patch.object(release.w, "command", side_effect=self.command))
        from athena import engineering_forge as forge
        self.enterContext(patch.object(forge,"installed",return_value=forge.render()))
        self.blob=self.enterContext(patch.object(release.subprocess,"check_output",
                                                 return_value=forge.render("linear").encode()))

    def command(self, root, *args):
        if args[0] == "omp":
            self.events.append(args[-1])
            return self.guard
        if args[0] == "git":
            return {"remote": self.origin, "symbolic-ref": "refs/heads/" + BRANCH,
                    "rev-parse": {"--show-toplevel":str(WORK.resolve()), "HEAD":HEAD,
                                  HEAD+"^{tree}":TREE}.get(args[-1], "common"),
                    "status": "", "show":BASE, "diff":self.changed, "ls-tree":"100644 blob file"}[args[1]]
        if "omp" in args:
            self.events.append("push")
            self.assertEqual(args[-4:-1], ("omp","bash","-c"))
            self.assertEqual(root,WORK)
            self.assertEqual(args[-1], f"git push --no-follow-tags --recurse-submodules=no origin {HEAD}:refs/heads/{BRANCH}")
            return ""
        self.assertIn("GH_PROMPT_DISABLED=1",args)
        self.assertEqual(args[args.index("--hostname")+1], "github.com")
        i = args.index("--method")
        method, path = args[i+1:i+3]
        fields = dict(x.split("=",1) for x in args[i+4::2])
        self.remote.append((method,path,fields))
        if path == "graphql":
            return json.dumps(dict(data=dict(repository=dict(pullRequest=self.review))))
        self.assertTrue(path.startswith("repos/Geeboh/TADA-Labs/"))
        endpoint = path.split("/",3)[3]
        if endpoint == "pulls":
            if method == "POST":
                self.events.append("create")
                self.assertEqual((fields["head"],fields["base"]), (BRANCH,"main"))
                return json.dumps(self.pull)
            return json.dumps(self.existing)
        if endpoint.startswith("git/matching-refs/"):
            return json.dumps(self.refs)
        if endpoint.endswith("/merge"):
            self.events.append("merge")
            self.assertEqual(method,"PUT")
            self.assertEqual((fields["sha"],fields["merge_method"]), (HEAD,"squash"))
            return json.dumps(dict(merged=True,sha=MERGED))
        return json.dumps({"pulls/23":self.pull, "git/ref/heads/main":dict(object=dict(sha=self.tip)),
                           "git/commits/"+MERGED:self.commit,
                           "actions/workflows/offline-lab-tests.yml/runs":dict(workflow_runs=[self.run])}[endpoint])

    def advance(self, pr=23, approved=HEAD):
        return release.advance(ROOT, WORK, BASE, HEAD, BRANCH, pr, approved)

    def test_create_and_merge_is_guarded_at_each_write(self):
        result = self.advance(0)
        self.assertEqual((result["stage"],result["pr"],result["merged"]),("merged",23,MERGED))
        self.assertEqual(self.events,[x for op in ("push","create","merge")
                                      for x in ("bash.enabled","bash.gitGuard",op)])

    def test_recover_acknowledgement_loss_after_creation_and_merge(self):
        self.existing = [self.pull]
        self.run["status"] = "in_progress"
        self.assertEqual(self.advance(0)["stage"], "published")
        self.pull.update(merged=True,state="closed",merge_commit_sha=MERGED)
        self.assertEqual(self.advance(0)["merged"], MERGED)
        self.commit["tree"]["sha"] = HEAD
        self.assertEqual(self.advance()["stage"], "held")
        self.assertFalse(self.events)

    def test_no_publication_on_scope_or_review_drift(self):
        self.assertEqual(self.advance(0, BASE)["stage"],"held")
        self.changed += "\nathena/updates.py"
        self.assertEqual(self.advance(0)["stage"],"held")
        self.assertFalse(self.remote)
        self.assertFalse(self.events)

    def test_fail_closed_if_remote_is_occupied_or_base_moved(self):
        self.refs = [dict(ref="refs/heads/"+BRANCH,object=dict(sha=BASE))]
        self.assertEqual(self.advance(0)["stage"],"held")
        self.tip = HEAD
        self.assertEqual(self.advance()["stage"],"held")
        self.assertFalse(self.events)

    def test_wrong_run_or_fork_never_merged(self):
        run = self.run
        for update in (dict(event="push"),dict(path="elsewhere"),dict(workflow_id=1),
                       dict(head_sha=BASE),dict(head_repository=dict(REPO,id=1)),dict(conclusion="failure")):
            self.run = dict(run, **update)
            self.assertEqual(self.advance()["stage"],"held")
        self.run = run
        self.pull["head"]["repo"] = dict(REPO,id=1)
        self.assertEqual(self.advance()["stage"],"held")
        self.assertFalse(self.events)

    def test_block_unresolved_reviews_and_unclean_merge(self):
        self.review["reviewThreads"]["nodes"] = [dict(isResolved=False)]
        self.assertEqual(self.advance()["stage"],"published")
        self.review["reviewThreads"]["nodes"] = [dict(isResolved=True)]
        self.review["latestOpinionatedReviews"]["nodes"] = [dict(state="CHANGES_REQUESTED")]
        self.assertEqual(self.advance()["stage"],"published")
        self.review["latestOpinionatedReviews"]["nodes"] = []
        self.pull["mergeable_state"] = "unstable"
        self.assertEqual(self.advance()["stage"],"published")
        self.assertNotIn("merge",self.events)

    def test_forbidden_blob_even_on_approved_path(self):
        self.blob.return_value = b"import subprocess"
        self.assertEqual(self.advance()["stage"],"held")
        self.assertFalse(self.remote)

    def test_fail_closed_on_guard_or_credentials(self):
        self.guard = "false"
        with self.assertRaisesRegex(RuntimeError,"deferred"):
            self.advance(0)
        self.assertNotIn("push",self.events)
        self.origin = "https://secret@other.example.org/org/repo"
        with self.assertRaises(RuntimeError) as fault:
            self.advance()
        self.assertNotIn("secret",str(fault.exception))
