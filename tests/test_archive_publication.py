"""Storage detection, durable publication ordering and adaptive group bounds."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from athena import archive_publication as a, operation_telemetry as ot


class ArchivePublication(unittest.TestCase):
    def test_mount_detection_uses_nested_visible_mount_and_escapes(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)/"with space"
            folder.mkdir()
            mount=str(folder).replace(" ",r"\040")
            mounts=f"1 0 0:0 / / rw - ext4 /dev/fixture rw\n2 1 0:1 / {mount} rw - zfs fixture rw\n"
            self.assertEqual(a.filesystem(folder,mountinfo=mounts),"zfs")
            self.assertEqual(a.filesystem(Path(tmp),mountinfo=mounts),"ext4")
            self.assertEqual(a.filesystem(folder,mountinfo="bad"),"unknown")
            self.assertEqual(a.filesystem(folder,mountinfo=mounts.replace("zfs","secret")),"unknown")

    def test_zfs_probe_uses_matched_complete_groups_and_rolls_back(self):
        g=a.Group("zfs")
        for _ in range(3): g.observe(1,512,512*4096,4,3.5)
        self.assertEqual(g.limit,4)
        # Comparable workload, but no verified throughput improvement.
        for _ in range(3): g.observe(4,2048,2048*4096,16,14)
        self.assertEqual(g.limit,1)
        for _ in range(30): g.observe(1,512,512*4096,4,3.5)
        self.assertIn(g.limit,(1,4))

    def test_group_learns_and_bounds(self):
        g=a.Group("zfs")
        for _ in range(3): g.observe(1,512,512*4096,5,4)
        for _ in range(3): g.observe(4,2048,2048*4096,6,4)
        self.assertEqual(g.limit,4)
        for _ in range(24): g.observe(4,2048,2048*4096,6,4)
        self.assertEqual(g.limit,8)
        for _ in range(5): g.observe(1,1,1024,1,0,pressure="memory pressure")
        self.assertEqual(g.limit,1)

    def test_partial_and_reused_only_groups_do_not_tune(self):
        g=a.Group("ext4")
        for _ in range(20):
            g.observe(0,512,1<<20,10,10)
            g.observe(1,0,0,10,10)
        self.assertEqual(g.limit,1)

    def test_group_syncs_every_file_before_one_directory_barrier(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)
            group=a.Publication(directory)
            calls=[]
            for i in range(4):
                name=str(i)*64
                path=directory/(name+".parquet")
                path.write_bytes(b"fixture")
                path.chmod(0o600)
                group.add(name,7)
            real_sync=os.fsync
            def sync(fd):
                calls.append(os.fstat(fd).st_size)
                real_sync(fd)
            with patch.object(a.os,"fsync",side_effect=sync),patch.object(a.journal,"sync_directory") as directory_sync:
                def check(path):
                    self.assertEqual(calls,[7]*4)
                    self.assertEqual(path,directory)
                directory_sync.side_effect=check
                group.flush()
                directory_sync.assert_called_once_with(directory)

    def test_file_failure_never_syncs_directory_or_reports_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)
            group=a.Publication(directory)
            for i in range(2): group.add(str(i)*64,10)
            with patch.object(a,"_sync_file",side_effect=OSError("injected")),patch.object(a.journal,"sync_directory") as ds:
                with self.assertRaises(OSError): group.flush()
                ds.assert_not_called()

    def test_interrupted_link_recovers_only_verified_private_staging_name(self):
        from hashlib import sha256
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp); stage=directory/".prepare-orphan"
            stage.mkdir(mode=0o700)
            raw=b"same staged payload"
            digest=sha256(raw).hexdigest()
            file=stage/"segment.parquet"
            file.write_bytes(raw); file.chmod(0o600)
            target=directory/(digest+".parquet")
            os.link(file,target)
            self.assertFalse(a.recover_staged_link(directory,target,len(raw),"0"*64))
            self.assertTrue(file.exists())
            self.assertTrue(a.recover_staged_link(directory,target,len(raw),digest))
            self.assertFalse(file.exists())
            self.assertEqual(target.read_bytes(),raw)
            self.assertEqual(target.stat().st_nlink,1)

    def test_byte_capped_group_probe_can_retire(self):
        g=a.Group("zfs")
        g.limit=8
        g.baseline=(4,4096,100.)
        for _ in range(3):
            g.observe(5,2560,2560*4096,20,15,byte_capped=True)
        self.assertIsNone(g.baseline)
        self.assertEqual(g.limit,8)

    def test_telemetry_contains_group_counts_not_paths(self):
        out=ot.public(dict(storage_filesystem="zfs",group_limit=4,pending_segments=2,
                           pending_bytes=32768,publication_groups=3,published_segments=8,source="/private"))
        self.assertEqual(out["storage_filesystem"],"zfs")
        self.assertEqual(out["group_limit"],4)
        self.assertNotIn("source",out)
        self.assertNotIn("storage_filesystem",ot.public({"storage_filesystem":"/secret"}))
