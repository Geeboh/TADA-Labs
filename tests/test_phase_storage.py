"""Offline model controls, exact ABBA, explicit resource semantics."""
import unittest
from unittest.mock import patch

from athena import phase_storage as s


class OfflineStorageTests(unittest.TestCase):
    def test_all_approved_packages_and_argus_adapter(self):
        self.assertEqual(set(s.TOPICS),{f"ASI-{i:02}" for i in range(1,9)}|{"argus-offline"})
        for topic in s.TOPICS:
            with self.subTest(topic=topic):
                arms=[s.probe(topic,arm) for arm in "ABBA"]
                self.assertTrue(all(a["checks"] for a in arms))
                self.assertEqual(len({a["source"] for a in arms}),1)
                self.assertEqual(len({a["output"] for a in arms}),1)
                self.assertEqual([a["arm"] for a in arms],list("ABBA"))
                self.assertTrue(all(a["protocol"]==s.PROTOCOL for a in arms))
                self.assertTrue(all(set(a["cost"])==set(s.COSTS) for a in arms))
                self.assertTrue(all(a["cost"]["Bio"] is None and a["cost"]["E"] is None for a in arms))
                self.assertTrue(all("model" in a["scope"] and a["limitations"] for a in arms))
                metric=s.TOPICS[topic][2]
                meters=[a["cost"][metric] if metric in s.COSTS else a["work"][metric] for a in arms]
                self.assertEqual(meters[0],meters[3])
                self.assertEqual(meters[1],meters[2])
                self.assertLess(meters[1],meters[0])

    def test_no_network_system_commands_or_opened_files(self):
        with (patch("builtins.open",side_effect=AssertionError("Unexpected file access")),
              patch("os.open",side_effect=AssertionError("Unexpected device access")),
              patch("subprocess.Popen",side_effect=AssertionError("Unexpected command")),
              patch("socket.socket",side_effect=AssertionError("Unexpected network access"))):
            for topic in s.TOPICS:
                self.assertTrue(s.probe(topic,"B")["checks"])

    def test_fixed_capacity_rejects_without_overwriting(self):
        image=s.VirtualImage(1024)
        image.allocate(b"abc",512)
        before=bytes(image.image)
        with self.assertRaises(ValueError):
            image.allocate(b"\x00"*1024,512)
        self.assertEqual(before,image.image)
        self.assertEqual(image.read(0,512),b"abc")
        image.image[0]^=1
        with self.assertRaises(ValueError):
            image.read(0,512)

    def test_archive_recovery_model_rejects_missing_and_corrupt_metadata(self):
        for share in (False,True):
            image,a,b=s.archive([b"alpha",b"beta"],share)
            self.assertEqual(s.restore_archive(image,(s.damaged(a),b)),["616c706861","62657461"])
            self.assertIsNone(s.restore_archive(image,(s.damaged(a),s.damaged(b))))
            image[-1]^=1
            self.assertIsNone(s.restore_archive(image,(a,b)))

    def test_interrupted_write_requires_matching_commit_record(self):
        old=[b"abc",b"def"]
        staged=b"ghi"
        malformed=s.checksum(staged)
        marker=malformed+s.checksum(malformed)
        self.assertEqual(s.recovery_state(old,1,staged,marker,False),old)
        staged=b"abcghi"
        valid=s.checksum(staged)
        marker=valid+s.checksum(valid)
        self.assertEqual(s.recovery_state(old,1,staged,marker,False),[b"abc",b"ghi"])
        self.assertEqual(s.recovery_state(old,1,staged,marker[:-1],False),old)
        self.assertEqual(s.recovery_state(old,1,s.damaged(staged),marker,False),old)

    def test_argus_rejects_incompatible_identity_and_corruption(self):
        wanted=s.identity(0)
        data=b"example"
        sha=s.backup_digest(wanted,data,b"x")
        good=(wanted,data,b"x",sha)
        wrong=("synthetic-vendor","incorrect-revision",wanted[2])
        for index in (False,True):
            self.assertEqual(s.backup([good],[wrong],index)[0],[None])
            self.assertEqual(s.backup([good,good],[wanted],index)[0],[None])
            self.assertEqual(s.backup([(wanted,b"other",b"x",sha)],[wanted],index)[0],[None])
            self.assertEqual(s.backup([good],[wanted],index)[0],[[data.hex(),"78"]])
            self.assertEqual(s.backup([(wanted,data+b"x",b"",sha)],[wanted],index)[0],[None])
            self.assertEqual(s.backup([(wrong,data,b"x",sha)],[wrong],index)[0],[None])

    def test_invalid_topic_arm(self):
        with self.assertRaises(ValueError):
            s.probe("physical-device","A")
        with self.assertRaises(ValueError):
            s.probe("ASI-01","C")
