"""Exercise LAN controls over real sockets using only isolated fixture data."""
from contextlib import closing, redirect_stdout
from http.client import HTTPConnection
from io import StringIO
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import Mock, patch

from athena import __main__ as cli, documentation, ledger, network, web, workspace


class LanDashboardTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        ledger.initialize(self.base).close()
        self.start = Mock()

    def listen(self, address):
        httpd = self.enterContext(web.server(self.base, 0, self.start, lan="auto"))
        self.assertEqual(httpd.server_address[0], address)
        self.assertEqual(web.url(httpd), f"http://{address}:{httpd.server_port}/")
        self.endpoint = httpd.server_address
        self.origin = web.url(httpd).rstrip("/")
        thread = Thread(target=httpd.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(httpd.shutdown)

    def simulated_lan(self):
        # Bind a second loopback address so a hard-coded loopback host cannot pass.
        self.enterContext(patch.object(network, "resolve", return_value="127.0.0.2"))
        self.enterContext(patch.object(network, "private", side_effect=lambda ip: ip == "127.0.0.1"))
        self.listen("127.0.0.2")

    def request(self, path, *, headers=None, change=None, code=200, source=None):
        with closing(HTTPConnection(*self.endpoint, timeout=5, source_address=source)) as conn:
            body = None if change is None else json.dumps(change)
            conn.request("GET" if body is None else "POST", path, body, headers or {})
            response = conn.getresponse()
            data = response.read()
            self.assertEqual(response.status, code, data[:120])
            self.assertIsNone(response.getheader("WWW-Authenticate"))
            self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
            return data

    def controls(self):
        html = self.request("/").decode()
        self.assertIn("LAN access is on", html)
        token = re.search(r'"X-Athena":"([0-9a-f]{64})"', html)[1]
        return {"Content-Type": "application/json", "Origin": self.origin, "X-Athena": token}

    def test_anonymous_view_and_control(self):
        self.simulated_lan()
        self.assertIn(b'href="/rules"', self.request("/"))
        self.assertIn(b"Foundational Rules", self.request("/rules"))
        self.assertIn(b"LAN access is on", self.request("/rules"))
        self.assertEqual(len(json.loads(self.request("/api/rules"))["groups"]), 4)
        headers = self.controls()
        self.request("/api/control", headers=headers, change={"mode": "running"})
        self.start.assert_called_once_with()
        self.request("/api/control", headers=headers, change={"slots": 3, "seconds": 60})
        status = json.loads(self.request("/api/status"))
        self.assertEqual((status["mode"], status["slots"]), ("running", 3))
        self.assertEqual(json.loads(self.request("/api/history"))["overall"]["done"], 0)
        index = documentation.build([])["index.html"]
        (self.base / "library").mkdir()
        (self.base / "library" / "index.html").write_bytes(index)
        self.assertEqual(self.request("/library/index.html"), index)

    def test_origin_host_form_and_peer_checks(self):
        self.simulated_lan()
        headers = self.controls()
        for override in ({"Origin": "http://other.example"}, {"Host": "other.example"},
                         {"Host": "127.0.0.2"}, {"X-Athena": "invalid"}):
            self.request("/api/control", headers=headers | override, change={"mode": "running"}, code=403)
        # Client-supplied proxy headers never override the address of the connecting peer.
        forged = headers | {"X-Forwarded-For": "127.0.0.1"}
        for path in ("/", "/api/status", "/library/index.html"):
            self.request(path, headers=forged, source=("127.0.0.3", 0), code=403)
        self.request("/api/control", headers=forged, source=("127.0.0.3", 0),
                     change={"mode": "running"}, code=403)
        self.start.assert_not_called()

    def test_url_command_requires_live_dashboard(self):
        address = "http://192.168.10.5:8789/"
        out = StringIO()
        with (patch.object(workspace, "home", return_value=self.base),
              patch("sys.argv", ["athena", "url"]), redirect_stdout(out)):
            with workspace.exclusive(self.base, "dashboard"):
                with self.assertRaisesRegex(ValueError, "starting"):
                    cli.main()
                (self.base / "dashboard.url").write_text(address + "\n")
                cli.main()
            self.assertEqual(out.getvalue().strip(), address)
            with self.assertRaises(ValueError):
                cli.main()

    @unittest.skipUnless(os.getenv("GITHUB_ACTIONS") == "true" and
                         os.getenv("RUNNER_ENVIRONMENT") == "github-hosted", "Hosted runner LAN only")
    def test_hosted_runner_private_interface(self):
        try:
            address = network.resolve("auto")
        except ValueError as exc:
            self.skipTest(str(exc))
        self.assertTrue(network.private(address))
        self.listen(address)
        self.request("/api/control", headers=self.controls(), change={"mode": "paused"})
        self.assertEqual(json.loads(self.request("/api/status"))["mode"], "paused")
        self.start.assert_not_called()
