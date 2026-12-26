from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import Mock

from athena import documentation, ledger, web, workspace


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        ledger.initialize(self.base).close()
        self.start = Mock()
        self.httpd = self.enterContext(web.server(self.base, 0, self.start))
        self.assertEqual(self.httpd.server_address[0], "127.0.0.1")
        self.origin = f"http://127.0.0.1:{self.httpd.server_port}"
        thread = Thread(target=self.httpd.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(self.httpd.shutdown)
        html = self.request("/").decode()
        self.assertNotIn("/*REPORT_STYLE*/", html)
        self.assertNotIn("__TOKEN__", html)
        instance = json.loads(self.request("/api/status"))["instance"]
        self.assertIn(f'next.instance !== "{instance}"', html)
        token = re.search(r'"X-Athena":"([0-9a-f]{64})"', html)[1]
        self.headers = {"Origin": self.origin, "X-Athena": token, "Content-Type": "application/json"}

    def request(self, path, code=200, body=None, headers=None):
        conn = HTTPConnection(*self.httpd.server_address, timeout=5)
        try:
            conn.request("GET" if body is None else "POST", path, body, headers or {})
            response = conn.getresponse()
            data = response.read()
            self.assertEqual(response.status, code, data[:120])
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
            if path.startswith("/library/"):
                self.assertIn("sandbox allow-scripts", response.getheader("Content-Security-Policy"))
            if code != 200:
                self.assertIn("error", json.loads(data))
            return data
        finally:
            conn.close()

    def post(self, change, code=200):
        return json.loads(self.request("/api/control", code, json.dumps(change), self.headers))

    def test_live_status_and_controls(self):
        self.assertEqual(json.loads(self.request("/api/status"))["mode"], "stopped")
        self.assertEqual(self.post({"mode": "running"}), {"ok": True})
        self.start.assert_called_once_with()
        with workspace.exclusive(self.base):
            self.post({"mode": "running"})
            self.start.assert_called_once_with()
        self.post({"lab": "LAB-001", "cap": 2, "paused": True})
        self.post({"slots": 4, "seconds": 8})
        self.post({"mode": "paused"})
        self.post({"topic": "Terrain", "level": 2})
        status = json.loads(self.request("/api/status"))
        self.assertIn({"topic": "terrain", "level": 2}, status["interests"])
        self.assertEqual((status["mode"], status["slots"], status["seconds"]), ("paused", 4, 8))
        lab = next(l for l in status["labs"] if l["lab"] == "LAB-001")
        self.assertEqual((lab["mode"], lab["cap"]), ("paused", 2))

    def test_origin_authentication_and_limits(self):
        body = b'{"mode":"running"}'
        for override in ({"Host": "example.org"}, {"Origin": "null"}, {"Origin": "http://localhost"},
                         {"X-Athena": "no"}, {"Origin": ""}):
            self.request("/api/control", 403, body, self.headers | override)
        self.request("/api/status", 403, headers={"Host": "example.org"})
        self.request("/", 403, headers={"Origin": "http://example.org"})
        self.request("/api/control", 403, body, {"X-Athena": self.headers["X-Athena"]})
        self.request("/api/control", 415, body, self.headers | {"Content-Type": "text/plain"})
        self.request("/api/control", 413, body.ljust(2049), self.headers)
        self.request("/api/control", 400, b"bad json", self.headers)
        self.request("/api/control", 404)
        self.request("/api/status", 404, body, self.headers)
        self.post({"slots": 0, "seconds": 2}, 400)
        self.post(["start"], 400)
        self.start.assert_not_called()
        self.assertEqual(json.loads(self.request("/api/status"))["mode"], "stopped")

    def test_only_generated_regular_files(self):
        folder = self.base / "library"
        folder.mkdir()
        name = documentation.page("LAB-001", "Test?", "trial").split("#")[0]
        for path, data in {**documentation.build([]), name: b"trial"}.items():
            (folder / path).write_bytes(data)
            self.assertEqual(self.request("/library/" + path), data)
        (folder / "notes.html").write_text("private")
        for path in ("notes.html", "../director.db", "%2e%2e/director.db", "q-x.html", ""):
            self.request("/library/" + path, 404)
        target = folder / name
        target.unlink()
        target.symlink_to(self.base / "director.db")
        self.request("/library/" + name, 404)
        target.unlink()
        os.mkfifo(target)
        self.request("/library/" + name, 404)
        folder.rename(self.base / "saved")
        folder.symlink_to(self.base / "saved")
        self.request("/library/index.html", 404)
