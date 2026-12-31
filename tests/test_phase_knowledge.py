import copy
from collections import Counter
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from athena import ledger, phase_knowledge as knowledge, research, synthesis


class PhaseKnowledge(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name)

    def test_inventory_preserves_ids_and_missing_source_status(self):
        # Simulate committed source captures with separate branch and edition
        # identities; the inventory must not depend on network or local checkout.
        registry=b"| LAB-001 | IDEA-034 | Numerical storage | approved | pilot only |\n"
        roadmap=b"| IDEA-034A | Original approved title | Critical | In progress |\n"
        fra=b"| F01-K | Constraint-assisted recovery | Pilot. Exact sums. |\n"
        pages=b'{"directions":[{"id":"F01-K","status":"tested","level":"Pilot","title":"Constraint-assisted recovery"}]}'
        handoff=b"| LAB-003 | Hypothesis | Changed valid cell |\n"
        coordination=b"| CE-01 | Canonical expression identities |\n"
        data={("main","docs/PROJECT-REGISTRY.md"):registry,
              ("main","projects/LAB-001/ROADMAP.md"):roadmap,
              ("main","docs/ATHENA-NEXT-PHASE.md"):coordination,
              ("fra","projects/LAB-F01/ROADMAP.md"):fra,
              ("pages","research.json"):pages,
              ("fra","projects/LAB-F01/TRANSFER.md"):handoff}
        sources={k:dict(path=k[1],ref=k[0],revision="a"*40,sha256="b"*64,status="captured") for k in data}
        sources[("tessera","projects/LAB-002/ROADMAP.md")]=dict(path="projects/LAB-002/ROADMAP.md",status="unavailable")
        with patch.object(knowledge,"_read_sources",return_value=(sources,data)):
            db=ledger.initialize(self.base)
            try:
                before=db.total_changes
                result=knowledge.inventory(self.base,db)
                self.assertEqual(before,db.total_changes)
            finally:
                db.close()
        byid={r["id"]:r for r in result["directions"]}
        self.assertEqual(set(byid),{"F01-K","IDEA-034A","CE-01"})
        self.assertEqual(byid["CE-01"]["kind"],"coordination")
        self.assertEqual(byid["IDEA-034A"]["records"][0]["title"],"Original approved title")
        self.assertEqual(byid["F01-K"]["public"]["status"],"tested")
        self.assertIsNone(byid["F01-K"]["production_admitted"])
        self.assertEqual(result["public_coverage"]["recorded_statuses"],{"tested":1})
        self.assertEqual(result["handoffs"][0]["status"],"Recorded offer; recipient acceptance not established")
        self.assertIn("unavailable",[x["status"] for x in result["source_status"]])
        self.assertIn("LAB-001",{r["id"] for r in result["programmes"]})

    def test_furl_external_knowledge_is_advisory_and_source_scoped(self):
        path = "docs/ATHENA-FURL-RESEARCH.md"
        key = ("main", path)
        data = {
            key: (
                b"| FURL-H01 | Historical adverse case | immutable source | Negative reported | observation | limitation | LAB-004 | replay |\n"
                b"| FURL-C01 | Documented algorithm | immutable source | description | boundary | FRA-01 |\n"
                b"| FURL-P01 | Future hypothesis | immutable source | proposal | boundary | METHODS |\n"
                b"| FURL-H02 | incomplete row | source |\n"
                b"| FURL-H03 | wrong row shape | source | x | y | z |\n"
                b"| FURL-P00 | invalid ID | source | proposal | boundary | recipient |\n"
                b"| URO-01 | not an original direction source | source | x | y | z |\n"
            ),
            ("main", "docs/URO-REGISTER.md"): b"| FURL-H99 | wrong source | ignored |\n",
            ("pages", "research.json"): b'{"directions":[{"id":"FURL-H01","status":"qualified"}]}',
        }
        sources = {k: dict(path=k[1], ref=k[0], revision="a"*40,
                           sha256="b"*64, status="captured") for k in data}
        result = knowledge.inventory(self.base, captured=(sources, data))
        by_id = {row["id"]: row for row in result["directions"]}
        self.assertIn(path, knowledge._SOURCES["main"])
        self.assertEqual(set(by_id), {"FURL-H01", "FURL-C01", "FURL-P01"})
        for row in by_id.values():
            self.assertEqual(row["kind"], "external research lead")
            self.assertIsNone(row["production_admitted"])
            self.assertIsNone(row["review"])
            self.assertIsNone(row["recipient_status"])
            self.assertNotIn("public", row)
            self.assertEqual(row["records"][0]["source"]["path"], path)
            self.assertEqual(row["records"][0]["source"]["revision"], "a"*40)
        self.assertIn("Negative reported", by_id["FURL-H01"]["records"][0]["recorded"])
        self.assertIsNone(result["public_coverage"])

    def test_furl_committed_intake_covers_pinned_source(self):
        path = "docs/ATHENA-FURL-RESEARCH.md"
        key = ("main", path)
        blob = (Path(__file__).resolve().parents[1] / path).read_bytes()
        source = {key: dict(path=path, ref="main", revision="a"*40,
                            sha256="b"*64, status="captured")}
        result = knowledge.inventory(self.base, captured=(source, {key: blob}))
        records = result["directions"]
        expected = ({f"FURL-H{i:02}" for i in range(1, 48)} |
                    {f"FURL-C{i:02}" for i in range(1, 18)} |
                    {f"FURL-P{i:02}" for i in range(1, 4)})
        self.assertEqual({row["id"] for row in records}, expected)
        for row in records:
            self.assertEqual(len(row["records"]), 1)
            self.assertEqual(row["kind"], "external research lead")
            self.assertIn(
                "https://github.com/rockenrooster/Furl/blob/ccdde1a5e79e46f7cffcaecd95cb73b588989427/",
                row["records"][0]["recorded"][0])
            self.assertIsNone(row["review"])
            self.assertIsNone(row["recipient_status"])
            self.assertIsNone(row["production_admitted"])
        self.assertIsNone(result["public_coverage"])

    def test_installed_git_snapshot_or_explicit_unavailable(self):
        result=knowledge.inventory(self.base,root=self.base)
        self.assertTrue(result["programmes"])
        self.assertFalse(result["directions"])
        self.assertTrue(all(r["status"]=="unavailable" for r in result["source_status"]))

    def test_only_source_roots_and_installed_revisions_may_resolve_inventory(self):
        sha = "1"*40
        def git(root, *args):
            return (sha+"\n").encode() if args[0]=="rev-parse" else b""
        with patch.object(knowledge, "_git", side_effect=git) as reader:
            # An empty directory under an enclosing checkout must not inherit it.
            with self.assertRaises(ValueError):
                knowledge._refs(self.base)
            reader.assert_not_called()
            for name in ("checkout", "linked", "versions/"+sha):
                root = self.base/name
                root.mkdir(parents=True)
                if name == "checkout":
                    (root/".git").mkdir()
                elif name == "linked":
                    (root/".git").touch()
                ref = sha if name.startswith("versions/") else "HEAD"
                self.assertEqual(knowledge._refs(root)["main"], (ref, sha))
                reader.assert_any_call(root,"rev-parse","--verify",ref+"^{commit}")

    def test_scorecard_keeps_measured_and_unknown_separate(self):
        history={"totals":dict(done=12,accepted=2,rejected=1,findings=3,unique_conditions=5,
                               repeated_conditions=2,unknown_conditions=5,salvaged=2,
                               transfers=1,slot_seconds=500,oldest_pending_finished=100)}
        result=knowledge.scorecard(history,[dict(evidence_id="study-1",revision="a"*40,topic="fused-pass",
                         decision={"supported":True,"gain":.5,"metric":"touched"})], observation_time=125)
        self.assertEqual(result["pending_review"],9)
        self.assertEqual(result["review_age_seconds"],25)
        self.assertAlmostEqual(result["observed_repeated_condition_rate"],2/7)
        self.assertEqual(result["measured_structural_savings"][0]["metric"],"touched")
        self.assertIsNone(result["qualified_discoveries_per_cpu_hour"])
        self.assertIsNone(result["semantic_duplication_rate"])
        self.assertEqual(result["history_totals_sha256"],knowledge.scorecard(history)["history_totals_sha256"])
        self.assertIsNone(knowledge.scorecard({})["assignments"])

    def test_contract_matches_exact_context_without_admission(self):
        arms=[dict(arm=a,protocol="next-phase-1",source="a"*64,output="b"*64,checks=True,
                   cost=dict(Bs=None,E=None,Tcpu=.2)) for a in "ABBA"]
        row=dict(id="study-1",revision="c"*40,implementation_revision="d"*40,arms=arms)
        for a in arms:
            a["contract"]=dict(domain="Exactly 32 generated blocks",limits=["No live data"])
        decision=dict(supported=True)
        contract=knowledge.applicability_contract(row,"exact-reuse",decision,owner="CE",recipient="LAB-001")
        context=knowledge.replay_context("exact-reuse",arms[0],"d"*40)
        self.assertEqual(context,contract["preconditions"])
        self.assertTrue(knowledge.applicability_match(contract,context))
        self.assertEqual(contract["domain"],"Exactly 32 generated blocks")
        self.assertIn("No live data",contract["limits"])
        self.assertEqual(contract["evidence"]["revision"],"c"*40)
        self.assertEqual(context["implementation_revision"],"d"*40)
        self.assertFalse(contract["production_admitted"])
        self.assertEqual(contract["recipient_status"],"candidate")
        # Identity independent of one attempt's timing and source evidence ID.
        copyrow=copy.deepcopy(row)
        copyrow["id"]="study-2"
        copyrow["arms"][0]["cost"]["Tcpu"]=.4
        other=knowledge.applicability_contract(copyrow,"exact-reuse",decision,owner="CE")
        self.assertEqual(contract["discovery_id"],other["discovery_id"])
        self.assertEqual(knowledge.matching_leads(iter([contract,other]),context),[contract])
        for field,value in (("input_sha256","e"*64),("implementation_revision","e"*40),
                            ("protocol","v3"),("topic","other"),("lab_pin",{}),("semantics","Other")):
            self.assertFalse(knowledge.applicability_match(contract,context|{field:value}))
        self.assertFalse(knowledge.applicability_match(contract,{k:v for k,v in context.items() if k!="lab_pin"}))
        bad=copy.deepcopy(row)
        bad["arms"][2]["output"]="e"*64
        with self.assertRaises(ValueError):
            knowledge.applicability_contract(bad,"exact-reuse",decision,owner="CE")
        with self.assertRaises(ValueError):
            knowledge.applicability_contract(row,"exact-reuse",{"supported":False},owner="CE")

    def test_recent_actual_fixed_probe_maps_not_global_equivalence(self):
        db=ledger.initialize(self.base)
        self.addCleanup(db.close)
        program=["L","U","add"]
        program2=["U","L","add"]
        sig=synthesis.signature(program)
        self.assertEqual(sig,synthesis.signature(program2))
        for number, p in enumerate((program,program2),100001):
            result=dict(lab="METHODS",case=number,decision="admitted",program=p,
                        measurements=[{"program":p,"signature":sig}])
            db.execute("""INSERT INTO trials(id,lab,number,state,result,digest)
                       VALUES(?, 'METHODS',?,'done',?,?)""",
                       (f"METHODS-{number}",number,research.dump(result),research.digest(result)))
        bad=dict(lab="METHODS",case=100003,decision="admitted",program=program,
                 measurements=[{"program":program,"signature":sig}])
        db.execute("""INSERT INTO trials(id,lab,number,state,result,digest)
                      VALUES('METHODS-100003','METHODS',100003,'done',?,?)""",
                   (research.dump(bad),"0"*64))
        before=db.total_changes
        sample=knowledge.method_sample(db)
        self.assertEqual(db.total_changes,before)
        self.assertEqual(sample["verified_admitted"],2)
        self.assertEqual(sample["unverified"],1)
        self.assertEqual(sample["fixed_probe_duplicate_rate"],.5)
        self.assertEqual(sample["distinct_syntax_same_probe_map"],1)
        self.assertIsNone(sample["semantic_duplication_rate"])


if __name__=="__main__":
    unittest.main()
