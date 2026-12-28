"""Private decision workflow regression; no paid session, data or Git changes."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import time
import unittest
from unittest.mock import patch

from athena import deep_dive as d, decision_centre as dc


class DecisionCentre(unittest.TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(TemporaryDirectory()))
        self.now=time.time()
        self.topic=dict(lab="LAB-001",question="Does the transform improve reconstruction?",
                        done=20,positive=5,negative=6,findings=1,example="LAB-001-00001",
                        dormant=False,exhausted=False)
        self.observe()
        self.item=d.dashboard(self.base)["active"][0]

    def observe(self,offset=0,topics=None,supplement=()):
        d.refresh(self.base,dict(generated=self.now+offset,
            history=dict(topics=[self.topic] if topics is None else topics,
                         decision_topics=list(supplement),
                         decision_questions=[t["question"] for t in supplement])),self.now+offset)

    def act(self,row,action,offset=0,**kw):
        return d.control(self.base,dict(id=row["id"],revision=row["revision"],action=action,**kw),self.now+offset)

    def current(self,archive=False):
        return d.dashboard(self.base)["archive" if archive else "active"][0]

    def test_full_briefing_before_any_decision_and_no_paid_call(self):
        item=self.item
        self.assertEqual(item["briefing"]["technical"]["scope"],item["scope"])
        for name in ("plain_english","motivation","method","validation","potential","limits","evidence"):
            self.assertTrue(item["briefing"][name],name)
        self.assertNotIn("decision_history",item)
        self.assertEqual(d.decision(self.base,item["id"])["history"][0]["action"],"Proposal created")
        with patch.object(d,"conduct") as call,patch.object(d,"live",return_value=True):
            d.work(self.base,"session")
            call.assert_not_called()

    def test_denied_reassessment_reopen_requires_fresh_explicit_approval(self):
        denied=self.act(self.item,"deny",reason="Not yet valuable")
        original=deepcopy(denied["scope"])
        self.topic.update(done=50,positive=14,negative=19,findings=3)
        self.observe(10,topics=[],supplement=[self.topic]) # outside the visible shortlist
        archived=self.current(True)
        self.assertEqual(archived["status"],"Denied")
        self.assertEqual(archived["scope"],original)
        self.assertEqual(archived["assessment"]["label"],"Strengthened")
        self.assertTrue(archived["assessment"]["recommend"])
        self.assertEqual(archived["assessment"]["delta"]["findings"],2)
        self.assertTrue(archived["assessment"]["complete_tracking"])
        with self.assertRaises(ValueError):
            self.act(denied,"reopen",11) # old assessment revision
        current=self.act(archived,"reopen",11)
        self.assertEqual(current["status"],"Proposed")
        self.assertNotIn("approval",current)
        with patch.object(d,"conduct") as call,patch.object(d,"live",return_value=True):
            d.work(self.base,"session",self.now+11)
            call.assert_not_called()
        approved=self.act(current,"approve",12,settings=current["settings"],mode=current["mode"])
        self.assertEqual(approved["approval"]["scope"]["findings"],3)
        with patch.object(d,"conduct",return_value="Hypothesis") as call,patch.object(d,"live",return_value=True):
            d.work(self.base,"session",self.now+13)
            d.work(self.base,"session",self.now+14)
            call.assert_called_once()
        journal=d.decision(self.base,current["id"])["history"]
        self.assertEqual([e["action"] for e in journal],["Proposal created","deny","reopen","approve","Worker consumed approval","Worker finished"])
        self.assertEqual(journal[1]["scope"],original)
        self.assertEqual(journal[1]["note"],"Not yet valuable")

    def test_reopen_unmatched_and_stale_never_executes(self):
        deferred=self.act(self.item,"defer",reason="Missing prerequisite")
        self.observe(10,topics=[])
        archived=self.current(True)
        self.assertEqual(archived["assessment"]["label"],"Inconclusive")
        reopened=self.act(archived,"reopen",11)
        with self.assertRaisesRegex(ValueError,"fresh exact-scope"):
            self.act(reopened,"approve",12,settings=reopened["settings"],mode=reopened["mode"])
        self.observe(13)
        current=self.current()
        with self.assertRaises(ValueError):
            self.act(current,"approve",3614,settings=current["settings"],mode=current["mode"])

    def test_revoke_approved_preserves_prior_frozen_approval(self):
        approved=self.act(self.item,"approve",settings=self.item["settings"],mode="auto")
        denied=self.act(approved,"deny",1)
        reopened=self.act(denied,"reopen",2)
        self.assertNotIn("approval",reopened)
        history=d.decision(self.base,reopened["id"])["history"]
        self.assertEqual(history[1]["approval"],approved["approval"])
        self.assertEqual(history[2]["approval"],approved["approval"])
        with patch.object(d,"conduct") as call,patch.object(d,"live",return_value=True):
            d.work(self.base,"session",self.now+3)
            call.assert_not_called()

    def test_legacy_recovery_reports_unreadable_without_overwriting(self):
        folder=self.base/"deep-dives"
        row=d._load(folder,self.item["id"])
        row.pop("decision_history");row.pop("assessment")
        row.update(status="Denied",archived=self.now,detail="Legacy denial",previous_archives=[self.now-100])
        d._save(folder,row)
        bad=folder/("0"*24+".json");bad.write_text("{broken")
        self.observe(1)
        result=d.dashboard(self.base)
        self.assertEqual(result["recovery"]["legacy"],1)
        self.assertEqual(result["recovery"]["unreadable"],["0"*24])
        self.assertEqual(bad.read_text(),"{broken")
        recovered=d.decision(self.base,row["id"])["history"]
        self.assertEqual(recovered[0]["action"],"Legacy record recovered")
        self.assertEqual(recovered[0]["status"],"Denied")
        self.assertEqual(recovered[0]["detail"],"Legacy denial")
        self.assertEqual(recovered[0]["previous_archives"],[self.now-100])

    def test_cross_lab_exact_text_is_lead_not_equivalence(self):
        denied=self.act(self.item,"deny")
        other=dict(self.topic,lab="LAB-002",done=40,negative=29,positive=3)
        self.observe(1,topics=[],supplement=[self.topic,other])
        a=next(r["assessment"] for r in d.dashboard(self.base)["archive"] if r["id"]==denied["id"])
        self.assertEqual(a["label"],"Cross-lab lead")
        self.assertEqual([p["lab"] for p in a["peers"]],["LAB-001","LAB-002"])
        self.assertIn("not scientific equivalence",a["boundary"])

    def test_new_proposal_ineligible_after_snapshot_cannot_be_approved(self):
        self.observe(1,topics=[])
        current=self.current()
        self.assertFalse(current["assessment"]["eligible"])
        self.assertNotEqual(current["revision"],self.item["revision"])
        for row in (self.item,current):
            with self.assertRaises(ValueError):
                self.act(row,"approve",2,settings=row["settings"],mode="auto")

    def test_structurally_invalid_records_and_orphan_report_do_not_crash(self):
        folder=self.base/"deep-dives"
        row=d._load(folder,self.item["id"])
        identity="e"*24
        broken=dict(row,id=identity,scope={"question":"Missing lab"})
        d._save(folder,broken)
        orphan="f"*24
        (folder/("report-"+orphan+".json")).write_text(json.dumps({"report":"No retained scope"}))
        result=d.dashboard(self.base)
        self.assertEqual(len(result["active"]),1)
        self.assertEqual(result["recovery"]["unreadable"],[identity])
        self.assertEqual(result["recovery"]["orphan_reports"],[orphan])
        self.assertIsNone(d.decision(self.base,identity))

    def test_approval_reserves_terminal_journal_capacity(self):
        folder=self.base/"deep-dives"
        row=d._load(folder,self.item["id"])
        # Fill the journal without altering proposal identity or settings.
        row["decision_history"].append(dict(action="Old",note="x"*(d.qualification_study.LIMIT-16000)))
        d._save(folder,row)
        with self.assertRaisesRegex(ValueError,"journal needs maintenance"):
            self.act(self.item,"approve",settings=self.item["settings"],mode="auto")
        self.assertEqual(d._load(folder,self.item["id"])["status"],"Proposed")

    def test_new_lab_does_not_change_frozen_cross_lab_scope(self):
        a=dict(self.topic,positive=18,negative=2)
        b=dict(self.topic,lab="LAB-002",positive=2,negative=18)
        self.observe(1,topics=[a,b])
        cross=next(r for r in d.dashboard(self.base)["active"] if r["scope"].get("labs"))
        denied=self.act(cross,"deny",2)
        c=dict(b,lab="LAB-003")
        self.observe(3,topics=[],supplement=[a,b,c])
        archived=next(r for r in d.dashboard(self.base)["archive"] if r["id"]==denied["id"])
        self.assertTrue(archived["assessment"]["eligible"])
        self.assertEqual(archived["scope"]["labs"],["LAB-001","LAB-002"])
        self.assertEqual(len(archived["assessment"]["peers"]),3)

    def test_crash_retained_report_is_visible_and_never_overwritten(self):
        approved=self.act(self.item,"approve",settings=self.item["settings"],mode="auto")
        folder=self.base/"deep-dives"
        report=folder/("report-"+approved["id"]+".json")
        report.write_text(json.dumps({"report":"Retained crash-boundary hypothesis"}))
        with patch.object(d,"conduct") as call,patch.object(d,"live",return_value=True):
            d.work(self.base,"session",self.now+1)
            call.assert_not_called()
        archived=self.current(True)
        self.assertEqual(archived["status"],"Interrupted")
        self.assertTrue(archived["report_conflict"])
        self.assertTrue(d.report(self.base,approved["id"])["unconfirmed"])
        reopened=self.act(archived,"reopen",2)
        with self.assertRaisesRegex(ValueError,"prior report"):
            self.act(reopened,"approve",3,settings=reopened["settings"],mode="auto")
        self.assertEqual(json.loads(report.read_text())["report"],"Retained crash-boundary hypothesis")

    def test_archive_has_no_one_hundred_record_cutoff(self):
        folder=self.base/"deep-dives"
        row=d._load(folder,self.item["id"])
        for i in range(101):
            identity=f"{i+1:024x}"
            historical=dict(row,id=identity,status="Denied",archived=self.now)
            historical.pop("assessment")
            d._save(folder,historical)
        self.assertEqual(d.dashboard(self.base)["archived_total"],101)
        self.assertEqual(len(d.dashboard(self.base)["archive"]),101)


if __name__=="__main__":
    unittest.main()
