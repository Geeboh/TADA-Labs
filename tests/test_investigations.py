"""Bounded, evidence-driven FRA-01 comparisons and exact recovery checks."""
import copy
import json
import subprocess
import sys
import unittest

from athena import investigations as studies, next_phase as phase, phase_atlas as atlas


def run_arms(topic, params):
    reports = [studies.probe(topic, params, tag) for tag in "ABBA"]
    # The guarded workers hand back JSON, including across crash recovery.
    return json.loads(json.dumps(reports, allow_nan=False))


class FollowUps(unittest.TestCase):
    def test_original_comparison_required_even_for_adverse_seed(self):
        topic = "CON-02"
        arms = run_arms(topic, {})
        decision = phase.compare(topic, arms)
        self.assertLess(decision["gain"], 0)
        proposals = studies.children(topic, {}, decision, arms)
        self.assertEqual({p["constant"] for p in proposals}, {1, 2, 3, 4})
        self.assertEqual(len(proposals), 5)
        self.assertEqual(proposals, studies.children(topic, {}, decision, arms))
        self.assertEqual([], studies.children(topic, {}, dict(decision, gain=1), arms))
        self.assertEqual([], studies.children(topic, {}, decision, arms[:3]))
        self.assertEqual([], studies.children("CE-02", {}, decision, arms))

    def test_every_study_has_an_exact_bounded_comparison(self):
        self.assertEqual(set(studies._PLAN), set(atlas.ORIGINAL_IDS))
        for topic, (a, contexts, b, levels, _) in studies._PLAN.items():
            with self.subTest(topic=topic):
                self.assertEqual(len(levels) & (len(levels) + 1), 0)
                self.assertEqual(len(levels), len(set(levels)))
                params = {a:contexts[0], b:levels[len(levels)//2]}
                arms = run_arms(topic, params)
                decision = studies.compare(topic, params, arms)
                self.assertEqual(decision["metric"], phase.TOPICS[topic][2])
                self.assertEqual(decision["supported"], decision["gain"] > 0)
                self.assertNotIn("gain", phase.compare(topic, arms))
                for arm in arms:
                    self.assertTrue(arm["checks"])
                    self.assertEqual(arm["contract"]["domain"], studies.describe(topic, params))
                    self.assertLess(len(json.dumps(arm).encode()), 65536)
                children = studies.children(topic, params, decision, arms)
                self.assertGreaterEqual(len(children), 2)
                self.assertEqual(len(children), len({c[b] for c in children}))
                for child in children:
                    self.assertEqual(child[a], params[a])
                    studies.describe(topic, child)
                    index = levels.index(child[b])+1
                    self.assertLess(index & -index, (len(levels)+1)//2)

    def test_query_mix_changes_the_next_conditions_and_stops_at_resolution_limit(self):
        def compare(residues, page_bytes):
            params = dict(residue_queries=residues, page_bytes=page_bytes)
            arms = run_arms("NUM-02", params)
            result = studies.compare("NUM-02", params, arms)
            children = studies.children("NUM-02", params, result, arms)
            return result["gain"], {p["page_bytes"] for p in children}

        loss, lower = compare(0, 16)
        tie, both = compare(4, 16)
        gain, higher = compare(8, 16)
        self.assertLess(loss, 0)
        self.assertEqual(tie, 0)
        self.assertGreater(gain, 0)
        self.assertTrue(lower and higher and both)
        self.assertTrue(min(lower) < min(higher))
        self.assertTrue(max(lower) < max(higher))
        self.assertEqual(compare(8, 128)[1], set())

    def test_reject_bad_identity_checks_and_nonrepeatable_values(self):
        topic = "BIT-02"
        params = dict(phase_bits=3, shifted_words=16)
        arms = run_arms(topic, params)
        decision = studies.compare(topic, params, arms)
        self.assertIn("gain", decision)
        for patch in (dict(arm="A"), dict(profile=atlas.PROFILE), dict(source="a"*64),
                      dict(output="a"*64), dict(checks=1), dict(params=dict(params, phase_bits=1)),
                      dict(details={}), dict(contract={}), dict(topic="BIT-03"),
                      dict(cost=dict(arms[1]["cost"], Tcpu=float("inf")))):
            with self.subTest(patch=patch):
                bad = copy.deepcopy(arms)
                bad[1].update(patch)
                self.assertNotIn("gain", studies.compare(topic, params, bad))
                self.assertEqual([], studies.children(topic, params, decision, bad))
        arms[2]["cost"]["Bs"] += 1
        arms[2]["details"]["value"] += 1
        self.assertNotIn("gain", studies.compare(topic, params, arms))
        for bad_params in (dict(params, phase_bits=True), dict(params, shifted_words=64),
                           dict(params, other=42), {"phase_bits":1}):
            with self.assertRaises(ValueError):
                studies.probe(topic, bad_params, "B")

    def test_guarded_module_entry_point(self):
        params = dict(stride=8, samples=112)
        stdout = subprocess.check_output(
            [sys.executable, "-B", "-S", "-m", "athena.investigations", "CON-12", json.dumps(params), "B"],
            timeout=20)
        self.assertLessEqual(len(stdout), 65536)
        packet = json.loads(stdout)
        self.assertEqual(packet["params"], params)
        self.assertEqual(packet["profile"], studies.PROFILE)
        self.assertTrue(packet["checks"])
