"""Dashboard API smoke tests (stdlib only)."""

from __future__ import annotations

import importlib.util
import json
import sys
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def load_module():
    path = ROOT / "examples" / "dashboard_server.py"
    spec = importlib.util.spec_from_file_location("dashboard_server", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestDashboardServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_module()
        # isolate results dir
        cls._orig = cls.mod.RESULTS_DIR
        cls.mod.RESULTS_DIR = ROOT / "backtest_results_test"
        if cls.mod.RESULTS_DIR.exists():
            for p in cls.mod.RESULTS_DIR.glob("*"):
                p.unlink()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), cls.mod.Handler)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        if cls.mod.RESULTS_DIR.exists():
            for p in cls.mod.RESULTS_DIR.glob("*"):
                p.unlink()
            cls.mod.RESULTS_DIR.rmdir()
        cls.mod.RESULTS_DIR = cls._orig

    def _open(self, path, data=None, method=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            method=method or ("POST" if data is not None else "GET"),
            headers={"Content-Type": "application/json"} if data is not None else {},
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=30) as r:
            return r.status, json.loads(r.read().decode())

    def test_health_and_index(self):
        status, body = self._open("/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=10) as r:
            html = r.read().decode()
        self.assertIn("Candle Signal", html)
        self.assertIn("Paper only", html)

    def test_run_and_last(self):
        status, body = self._open(
            "/api/run",
            data=json.dumps({"csv": "examples/fixtures/sample_ohlcv.csv", "threshold": 70}).encode(),
        )
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertGreaterEqual(body["result"]["metrics"]["trades"], 1)
        status2, last = self._open("/api/last")
        self.assertTrue(last["ok"])
        self.assertEqual(last["result"]["metrics"]["trades"], body["result"]["metrics"]["trades"])


if __name__ == "__main__":
    unittest.main()
