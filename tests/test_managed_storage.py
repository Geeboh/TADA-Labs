"""Managed lifecycle and real private provisioning, without host service changes."""
from contextlib import closing
import errno
import json
import os
from pathlib import Path
import runpy
import sqlite3
import stat
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from athena import environment, ledger, managed_storage, operational_storage, backend

ROOT=Path(__file__).resolve().parents[1]


def install_inherited_acl(path):
    """A real POSIX default ACL reproducing group-writable venv directories
    even under umask 0077. Use the current UID so user namespaces can map it."""
    entries=[(1,7,-1),(2,7,os.getuid()),(4,7,-1),(16,7,-1),(32,5,-1)]
    acl=struct.pack("<I",2)+b"".join(struct.pack("<HHI",tag,perm,uid&0xffffffff)
                                    for tag,perm,uid in entries)
    try:
        os.setxattr(path,"system.posix_acl_default",acl)
    except OSError as exc:
        if exc.errno not in (errno.ENOTSUP,errno.EOPNOTSUPP): raise
        if os.environ.get("ATHENA_REQUIRE_POSIX_ACL")=="1": raise
        return False
    return True


class EnvironmentLifecycle(unittest.TestCase):
    def test_owned_venv_idempotent_and_installer_selects_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            env=environment.ensure(base)
            self.assertEqual(env.name,".venv")
            self.assertEqual(environment.ensure(base),env)
            self.assertEqual(environment.read_ready(base,False),env)
            app=runpy.run_path(str(ROOT/"athena-install"))
            self.assertEqual(app["runtime_python"](base,ROOT),str(env/"bin/python"))
            self.assertEqual(subprocess.check_output([str(env/"bin/python"),"-I","-c","import sys;print(sys.prefix)"],text=True).strip(),str(env))
            self.assertIsNone(environment.storage_site(base))
            # Failed dependency environment publication cannot change SQLite environment.
            with patch.object(environment,"qualify",side_effect=RuntimeError("failed")):
                with self.assertRaises(RuntimeError):
                    environment.ensure(base)
            self.assertEqual(environment.read_ready(base,False),env)

    def test_inherited_acl_cannot_make_managed_generation_group_writable(self):
        self.qualification_phases={}
        phases=self.qualification_phases
        fsync=os.fsync
        def measured_sync(fd):
            start=time.monotonic()
            try:
                return fsync(fd)
            finally:
                phases["fsync"]=phases.get("fsync",0)+time.monotonic()-start
                phases["fsync_calls"]=phases.get("fsync_calls",0)+1
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            base=Path(tmp)
            started=time.monotonic()
            if not install_inherited_acl(base): self.skipTest("Filesystem does not support POSIX ACLs")
            original=os.getxattr(base,"system.posix_acl_default")
            old=os.umask(0o077)
            try:
                probe=base/"inherited-probe"
                probe.mkdir()
                self.assertEqual(stat.S_IMODE(probe.stat().st_mode),0o775)
                phases["acl_probe"]=time.monotonic()-started
                started=time.monotonic()
                # Observe every real fsync; no durability or ACL call is replaced.
                with patch.object(environment.os,"fsync",measured_sync):
                    env=environment.ensure(base)
                phases["fresh_environment"]=time.monotonic()-started
                self.assertEqual(os.umask(0o077),0o077)
            finally: os.umask(old)
            self.assertEqual(os.getxattr(base,"system.posix_acl_default"),original)
            self.assertEqual(os.getxattr(base/"environments","system.posix_acl_default"),original)
            self.assertNotIn("system.posix_acl_default",os.listxattr(env.parent))
            self.assertNotIn("system.posix_acl_access",os.listxattr(env.parent))
            site=environment.site_packages(env)
            self.assertEqual(site.stat().st_mode&0o077,0)
            started=time.monotonic()
            self.assertEqual(environment.ensure(base),env)
            phases["reuse_environment"]=time.monotonic()-started

    def test_legacy_group_writable_environment_is_retained_but_never_selected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            current_contract=environment.contract
            def old_contract(storage):
                result=current_contract(storage)
                result.pop("permissions")
                return result
            with patch.object(environment,"contract",side_effect=old_contract):
                legacy=environment.ensure(base)
                old_receipt=base/"environments"/(environment.key(False)+".json")
                old_receipt_bytes=old_receipt.read_bytes()
            old_site=environment.site_packages(legacy)
            old_site.chmod(0o775)
            self.assertIsNone(environment.read_ready(base,False))
            fresh=environment.ensure(base)
            self.assertNotEqual(fresh,legacy)
            self.assertEqual(old_site.stat().st_mode&0o777,0o775)
            self.assertEqual(old_receipt.read_bytes(),old_receipt_bytes)
            self.assertEqual(environment.read_ready(base,False),fresh)

    def test_copied_template_group_write_removed_only_before_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            original=environment.venv.EnvBuilder.create
            def copy_template_mode(builder,path):
                original(builder,path)
                # Mirrors Conda/CPython template copymode overriding umask.
                (Path(path)/"bin"/"activate").chmod(0o664)
            with patch.object(environment.venv.EnvBuilder,"create",copy_template_mode):
                env=environment.ensure(base)
            activate=env/"bin"/"activate"
            self.assertEqual(activate.stat().st_mode&0o777,0o644)
            activate.chmod(0o664)
            with self.assertRaisesRegex(ValueError,"Unsafe managed environment artifact"):
                environment.ensure(base)
            self.assertEqual(activate.stat().st_mode&0o777,0o664)

    def test_fresh_generation_never_chmods_external_or_hardlinked_artifact(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            external=base/"external"
            external.write_text("unchanged")
            external.chmod(0o664)
            original=environment.venv.EnvBuilder.create
            def linked(builder,path):
                original(builder,path)
                os.link(external,Path(path)/"bin"/"copied")
            with patch.object(environment.venv.EnvBuilder,"create",linked):
                with self.assertRaisesRegex(ValueError,"Unsafe generated environment artifact"):
                    environment.ensure(base)
            self.assertIsNone(environment.read_ready(base,False))
            self.assertEqual(external.stat().st_mode&0o777,0o664)

    def test_new_generation_permission_drift_fails_before_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            env=environment.ensure(Path(tmp))
            site=environment.site_packages(env)
            injected=site/"injected.py"
            injected.write_text("raise RuntimeError('must not execute')")
            injected.chmod(0o664)
            with patch.object(subprocess,"run") as invoke:
                with self.assertRaisesRegex(ValueError,"Unsafe managed environment artifact"):
                    environment.qualify(env,False)
                invoke.assert_not_called()
            site.chmod(0o775)
            with self.assertRaisesRegex(ValueError,"Unsafe managed site-packages"):
                environment.site_packages(env)

    def test_external_link_and_acl_removal_failure_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            with patch.object(environment.os,"removexattr",side_effect=PermissionError(errno.EPERM,"ACL removal refused")):
                with self.assertRaises(PermissionError): environment.ensure(base)
            self.assertIsNone(environment.read_ready(base,False))
            env=environment.ensure(base)
            (environment.site_packages(env)/"external").symlink_to(ROOT)
            with self.assertRaisesRegex(ValueError,"External managed environment link"):
                environment.qualify(env,False)

    def test_failed_new_generation_never_published(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            previous=os.umask(0o022)
            try:
                with patch.object(environment,"qualify",side_effect=RuntimeError("failed")):
                    with self.assertRaises(RuntimeError): environment.ensure(base)
                self.assertEqual(os.umask(0o022),0o022)
                self.assertIsNone(environment.read_ready(base,False))
                self.assertTrue(environment.ensure(base).is_dir())
                self.assertEqual(os.umask(0o022),0o022)
            finally: os.umask(previous)

    def test_backup_exact_and_private_and_tamper_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)/"athena";base.mkdir(mode=0o700)
            (base/"evidence").write_bytes(b"evidence\x00\xff")
            (base/"pointer").symlink_to("evidence")
            archive=managed_storage.backup(base)
            self.assertEqual(archive.stat().st_mode&0o777,0o600)
            managed_storage.verify_backup(base,archive)
            (base/"evidence").write_bytes(b"other")
            with self.assertRaises(ValueError): managed_storage.verify_backup(base,archive)

    def test_pending_source_never_provisions_or_cuts_over(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)/"athena";base.mkdir()
            with closing(ledger.initialize(base)) as db:
                ledger.control(db,{"mode":"running"})
            with patch.object(backend,"driver"),patch.object(environment,"ensure"):
                with patch.object(managed_storage,"backup") as backup,patch.object(managed_storage,"provision") as provision:
                    with self.assertRaises(ValueError): managed_storage.setup(base,provisioner=provision)
                    backup.assert_not_called();provision.assert_not_called()
            self.assertEqual(backend.name(base),"sqlite")

    def test_provisioning_receipt_private_and_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            data=managed_storage.local_config(base)
            self.assertEqual(managed_storage.local_config(base),data)
            self.assertEqual((base/managed_storage.CONFIG).stat().st_mode&0o777,0o600)

    def test_cli_setup_drains_and_verifies_before_launch_and_redacts_dsn(self):
        import argparse
        from athena import __main__ as cli
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            args=argparse.Namespace(command="storage",action="setup",start=True,backup_confirmed=False)
            events=[]
            def command(argv,**kw):
                name=argv[-1] if argv[-1] in ("stop","launch") else "doctor"
                events.append(name)
                if name=="launch":
                    self.assertNotIn("ATHENA_POSTGRES_DSN",kw["env"])
            app={"drain":lambda *a:events.append("drain"),"selected_address":lambda *a:"127.0.0.1",
                 "run_doctor":lambda command,root:subprocess.run(command,cwd=root,check=True,timeout=600)}
            def setup(*a):
                events.append("setup")
                return {"backend":"postgresql"}
            with (patch.object(cli,"cli",return_value=args),patch.object(cli.workspace,"home",return_value=base),
                  patch.object(cli.workspace,"guard"),patch.object(cli,"show"),patch.object(runpy,"run_path",return_value=app),
                  patch.object(managed_storage,"setup",side_effect=setup),
                  patch.object(subprocess,"run",side_effect=command),
                  patch.dict(os.environ,{"ATHENA_POSTGRES_DSN":"fixture-private"})):
                cli.main()
            self.assertEqual(events,["stop","drain","doctor","setup","doctor","launch"])

    def test_service_checks_do_not_modify_responsive_or_unsupported_cluster(self):
        with (patch.object(os,"geteuid",return_value=0),patch.object(managed_storage.shutil,"which",return_value="/usr/bin/psql"),
              patch.object(Path,"glob",return_value=[Path("/usr/lib/postgresql/16/bin/postgres")]),
              patch.object(managed_storage,"run_admin",return_value="160002") as admin,
              patch.object(subprocess,"run") as process):
            managed_storage.ensure_service()
            admin.assert_called_once_with("SHOW server_version_num")
            process.assert_not_called()
            admin.return_value="150000"
            with self.assertRaisesRegex(ValueError,"16"):
                managed_storage.ensure_service()
            process.assert_not_called()


@unittest.skipUnless(os.environ.get("ATHENA_TEST_POSTGRES_DSN"),"dedicated PostgreSQL required")
class ManagedPostgres(unittest.TestCase):
    def test_managed_environment_provision_and_migrate(self):
        import psycopg
        dsn=os.environ["ATHENA_TEST_POSTGRES_DSN"]
        info=psycopg.conninfo.conninfo_to_dict(dsn)
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            base=Path(tmp)/"athena";base.mkdir(mode=0o700)
            # ACL on environment root only: don't change unrelated runtime files.
            env_root=base/"environments";env_root.mkdir(mode=0o700)
            install_inherited_acl(env_root)
            with closing(ledger.initialize(base)) as db:
                ledger.control(db,{"slots":64,"seconds":60})
            full=environment.ensure(base,True)
            self.assertFalse(environment.site_packages(full).stat().st_mode&0o022)
            child=r"""
import json,os,sys
from pathlib import Path
from contextlib import closing
from athena import backend,managed_storage,ledger,operational_storage
base=Path(sys.argv[1])
psycopg=backend.driver(base)
def admin(sql):
    with psycopg.connect(os.environ["ATHENA_TEST_POSTGRES_DSN"],autocommit=True) as conn:
        cursor=conn.execute(sql)
        row=cursor.fetchone() if cursor.description else None
        if row is None: return ""
        value=row[0]
        return "t" if value is True else "f" if value is False else str(value)
def provision(base):
    args=dict(admin=admin,service=lambda:None,host=sys.argv[2],port=int(sys.argv[3]))
    def interrupted(sql):
        if sql.startswith("CREATE DATABASE "): raise RuntimeError("fixture interrupted before DB creation")
        return admin(sql)
    try: managed_storage.provision(base,admin=interrupted,service=lambda:None,host=sys.argv[2],port=int(sys.argv[3]))
    except RuntimeError: pass
    else: raise AssertionError("Expected provisioning interruption")
    first=managed_storage.provision(base,**args)
    assert first==managed_storage.provision(base,**args)
    return first
answer=managed_storage.setup(base,provisioner=provision)
assert answer["backend"]=="postgresql" and Path(answer["backup"]).is_file()
assert managed_storage.setup(base,provisioner=lambda _:None)["already_active"]
with closing(ledger.connect(base)) as db:
    assert ledger.settings(db)["slots"]==64
    assert db.concurrent
    with db:
        db.execute("INSERT INTO interests VALUES('lifecycle-fixture',1)")
answer=operational_storage.rollback(base,backup_confirmed=True)
assert answer["backend"]=="sqlite"
with closing(ledger.connect(base)) as db:
    assert db.execute("SELECT level FROM interests WHERE topic='lifecycle-fixture'").fetchone()[0]==1
"""
            try:
                subprocess.run([str(full/"bin/python"),"-B","-S","-c",child,str(base),
                     info.get("host","127.0.0.1"),str(info.get("port",5432))],cwd=ROOT,check=True,timeout=180)
            finally:
                receipt=base/managed_storage.CONFIG
                if receipt.exists():
                    name=json.loads(receipt.read_text())["name"]
                    self.assertRegex(name,managed_storage.NAME)
                    # Dedicated test instance only, never production.
                    with psycopg.connect(dsn,autocommit=True) as admin:
                        admin.execute("DROP DATABASE IF EXISTS "+name+" WITH (FORCE)")
                        admin.execute("DROP ROLE IF EXISTS "+name)
