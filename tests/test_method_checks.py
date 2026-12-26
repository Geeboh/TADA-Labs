"""Witness correctness failures even when a broken encoder agrees with its decoder."""
from hashlib import sha256
from unittest import TestCase
from unittest.mock import patch
import zlib

from athena import method_checks as checks, synthesis


RULE = ["U", "L", "max", "D", "avg"]


class MethodAdmissionTests(TestCase):
    def test_held_out_screen_and_null_candidate(self):
        screen = checks.qualify(RULE, 1)
        self.assertTrue(screen["passed"])
        self.assertEqual(screen, checks.qualify(RULE, 1))
        self.assertNotEqual(screen["input_sha256"], checks.qualify(RULE, 2)["input_sha256"])
        self.assertEqual({r["width"] for r in screen["measurements"]}, {23, 29})
        null = checks.qualify(["L", "L", "sub"], 1)
        self.assertFalse(null["passed"])
        self.assertEqual([r["bytes"] - r["raw"] for r in null["measurements"]], [4, 4])
        for invalid in ([], ["L", "add"], ["U", "?"], ["L"] * 24):
            with self.assertRaises(ValueError):
                checks.qualify(invalid, 1)

    def test_common_mode_defect_cannot_pass(self):
        with patch.object(synthesis, "encode", lambda p, data, width: data), \
             patch.object(synthesis, "decode", lambda p, data, width: data):
            with self.assertRaisesRegex(ValueError, "independent"):
                checks.qualify(RULE, 1)
        with patch.object(synthesis, "decode", return_value=b""):
            with self.assertRaisesRegex(ValueError, "round trip"):
                checks.qualify(RULE, 1)

    def test_packet_accounting_and_malformed_frames(self):
        raw = bytes((255, 0, 1, 254))
        # max(above, left) averaged with diagonal, integer floor, missing values zero
        residual = bytes((255, 129, 130, 126))
        frame = checks._packet(3, RULE, raw, 2)
        self.assertEqual(len(frame), 3 + 4 + 1 + len(RULE) + len(zlib.compress(residual, 6)))
        self.assertEqual(checks._unpack(frame), raw)
        self.assertEqual(zlib.decompress(frame[4+len(RULE):-4]), residual)
        with self.assertRaises(ValueError):
            checks._unpack(frame[:-1])
        for body in (frame[:-4] + b"x", frame[:-5], frame[:4] + b"\xff" + frame[5:-4],
                     frame[:3] + b"\x00" + frame[4:-4], frame[:2] + b"\x03" + frame[3:-4]):
            with self.assertRaises(ValueError):
                checks._unpack(body + zlib.crc32(body).to_bytes(4, "big"))
        for width in (0, 256, 3, True):
            with self.assertRaises(ValueError):
                checks.cost(RULE, raw, width)

    def test_transfers_replay_and_tampering(self):
        seen = {r["input_sha256"] for r in checks.qualify(RULE, 1)["measurements"]}
        for lab in checks.LABS:
            result = checks.investigate(lab, 100000, RULE, 1)
            checks.verify(lab, 100000, RULE, 1, result)
            self.assertEqual(len(result["cases"]), 2)
            fixtures = checks.fixtures(lab, 100000, 1)
            for (_, data, width), row in zip(fixtures, result["measurements"], strict=True):
                self.assertNotIn(row["input_sha256"], seen)
                self.assertEqual(sha256(data).hexdigest(), row["input_sha256"])
                seen.add(row["input_sha256"])
                self.assertEqual(checks.cost(RULE, data, width), row["bytes"])
                self.assertEqual(7 + len(zlib.compress(data, 6)), row["raw"])
            self.assertNotEqual(fixtures, checks.fixtures(lab, 100000, 2))
            self.assertNotEqual(fixtures, checks.fixtures(lab, 100001, 1))
            result["measurements"][0]["bytes"] -= 1
            with self.assertRaisesRegex(ValueError, "replay"):
                checks.verify(lab, 100000, RULE, 1, result)
        for request in (("LAB-002", 1, 1), ("FRA-01", True, 1), ("LAB-001", 1, -1)):
            with self.assertRaises(ValueError):
                checks.fixtures(*request)
