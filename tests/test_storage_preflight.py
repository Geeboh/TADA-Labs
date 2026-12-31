from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from athena import backend, storage_preflight, postgres_ledger


class Failure(Exception):
    sqlstate=None


class Preflight(unittest.TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.marker=self.base/backend.MARKER
        self.cfg=dict(contract=1,backend="postgresql",dsn="password=SECRET_PRIVATE",
                      authority_id="id",schema="schema",source_sha256="hash",phase="active")
        self.marker.write_text(json.dumps(self.cfg))
        self.marker.chmod(0o600)

    def run_probe(self,driver):
        output=io.StringIO()
        with patch.object(backend,"driver",return_value=driver), redirect_stdout(output), \
                patch.object(storage_preflight,"free_space",return_value=723):
            code=storage_preflight.report(self.base)
        self.assertNotIn("SECRET_PRIVATE",output.getvalue())
        return code,output.getvalue()

    def test_connectivity_failure_and_disk_pressure_are_actionable(self):
        driver=SimpleNamespace(Error=Failure,connect=MagicMock(side_effect=Failure(
            "connection refused for password=SECRET_PRIVATE")))
        code,output=self.run_probe(driver)
        self.assertEqual(code,1)
        self.assertIn("723 MiB",output)
        self.assertIn("pg_lsclusters",output)
        self.assertIn("installation not advanced",output)
        self.assertEqual(json.loads(self.marker.read_text()),self.cfg)
        fd=backend.lock(self.base,exclusive=True)
        import os
        os.close(fd)

    def test_success_only_reads_and_leaves_full_doctor_required(self):
        driver=SimpleNamespace(Error=Failure,connect=MagicMock())
        conn=driver.connect.return_value.__enter__.return_value
        conn.execute.return_value.fetchone.return_value=(1,)
        code,output=self.run_probe(driver)
        self.assertEqual(code,0)
        self.assertIn("full doctor still required",output)
        driver.connect.assert_called_once_with(self.cfg["dsn"],autocommit=True,connect_timeout=5)
        self.assertEqual([c.args[0] for c in conn.execute.call_args_list],
                         ["SET default_transaction_read_only=on","SET statement_timeout='3s'","SELECT 1"])

    def test_missing_marker_and_interrupted_transition_fail_closed(self):
        driver=SimpleNamespace(Error=Failure,connect=MagicMock())
        self.cfg["phase"]="migration-prepared"
        self.marker.write_text(json.dumps(self.cfg))
        self.assertEqual(self.run_probe(driver)[0],1)
        self.marker.unlink()
        (self.base/"ledger-native-history").touch()
        self.assertEqual(self.run_probe(driver)[0],1)
        driver.connect.assert_not_called()

    def test_standalone_probe_has_hard_deadline(self):
        with patch.object(subprocess,"run",side_effect=subprocess.TimeoutExpired("fixture",25)) as run, \
                redirect_stdout(io.StringIO()) as output:
            self.assertEqual(storage_preflight.bounded_report(self.base),1)
        self.assertEqual(run.call_args.kwargs["timeout"],25)
        self.assertIn("timed out",output.getvalue())

    def test_fresh_state_does_not_create_authority_lock(self):
        self.marker.unlink()
        driver=SimpleNamespace(Error=Failure,connect=MagicMock())
        self.assertEqual(self.run_probe(driver)[0],0)
        self.assertFalse((self.base/"ledger-authority.lock").exists())
        driver.connect.assert_not_called()

    def test_availability_error_preserves_existing_retry_contract(self):
        exc=Failure("password authentication failed SECRET_PRIVATE")
        exc.sqlstate="28P01"
        failure=postgres_ledger.Session._availability("PostgreSQL connection unavailable",exc)
        self.assertEqual(str(failure),"PostgreSQL connection unavailable")
        self.assertEqual(failure.sqlstate,"28P01")
        self.assertIn("authentication",failure.postgres_diagnostic)
        self.assertNotIn("SECRET_PRIVATE",failure.postgres_diagnostic)
