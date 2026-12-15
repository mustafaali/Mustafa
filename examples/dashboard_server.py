#!/usr/bin/env python3
"""
Local web dashboard for Candle Signal paper backtests.

  python3 examples/dashboard_server.py

Then open http://127.0.0.1:8765/

Stdlib only. Reuses backtest/engine.py. Does not place orders.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backtest.engine import (  # noqa: E402
    BacktestConfig,
    load_ohlcv_csv,
    result_to_json,
    run_backtest,
)

DASHBOARD_DIR = ROOT / "dashboard"
RESULTS_DIR = ROOT / "backtest_results"
DEFAULT_CSV = ROOT / "examples" / "fixtures" / "sample_ohlcv.csv"
MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
}


def latest_path() -> Path:
    return RESULTS_DIR / "latest.json"


def save_result(payload: dict) -> Path:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2)
    latest_path().write_text(text)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    archived = RESULTS_DIR / f"run_{stamp}.json"
    archived.write_text(text)
    return latest_path()


def load_latest() -> dict | None:
    path = latest_path()
    if not path.is_file():
        return None
    return json.loads(path.read_text())


def resolve_csv(raw: str | None) -> Path:
    if not raw:
        return DEFAULT_CSV
    path = Path(raw)
    if not path.is_absolute():
        path = (ROOT / path).resolve()
    else:
        path = path.resolve()
    # Stay inside the repo for safety
    try:
        path.relative_to(ROOT.resolve())
    except ValueError as exc:
        raise ValueError("CSV path must be inside the repository") from exc
    return path


def execute_backtest(body: dict) -> dict:
    csv_path = resolve_csv(body.get("csv"))
    if not csv_path.is_file():
        raise FileNotFoundError(f"CSV not found: {csv_path}")
    cfg = BacktestConfig(
        score_threshold=int(body.get("threshold", 70)),
        fee_bps=float(body.get("fee_bps", 0) or 0),
        htf_factor=int(body.get("htf_factor", 4)),
        block_high_vol=not bool(body.get("allow_high_vol", False)),
        symbol=str(body.get("symbol") or "FIXTURE:SAMPLE"),
        timeframe=str(body.get("timeframe") or "60"),
    )
    result = run_backtest(load_ohlcv_csv(csv_path), cfg)
    payload = json.loads(result_to_json(result))
    payload["_saved_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    payload["_csv"] = str(csv_path.relative_to(ROOT))
    save_result(payload)
    return payload


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj: dict) -> None:
        self._send(code, json.dumps(obj).encode(), "application/json; charset=utf-8")

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/api/health":
            return self._json(200, {"ok": True, "message": "Candle Signal paper dashboard"})
        if path == "/api/last":
            latest = load_latest()
            if latest is None:
                return self._json(200, {"ok": False, "message": "No saved backtest yet"})
            return self._json(200, {"ok": True, "result": latest})
        if path in ("/", "/index.html"):
            return self._file(DASHBOARD_DIR / "index.html")
        # static assets from dashboard/
        rel = path.lstrip("/")
        if ".." in rel or rel.startswith("/"):
            return self._json(400, {"ok": False, "message": "bad path"})
        candidate = (DASHBOARD_DIR / rel).resolve()
        try:
            candidate.relative_to(DASHBOARD_DIR.resolve())
        except ValueError:
            return self._json(404, {"ok": False, "message": "not found"})
        if candidate.is_file():
            return self._file(candidate)
        return self._json(404, {"ok": False, "message": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path != "/api/run":
            return self._json(404, {"ok": False, "message": "not found"})
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(raw.decode() or "{}")
            if not isinstance(body, dict):
                raise ValueError("body must be a JSON object")
            result = execute_backtest(body)
        except Exception as err:  # surface config/data errors to the UI
            return self._json(400, {"ok": False, "message": str(err)})
        return self._json(200, {"ok": True, "result": result})

    def _file(self, path: Path) -> None:
        data = path.read_bytes()
        self._send(200, data, MIME.get(path.suffix.lower(), "application/octet-stream"))

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve the Candle Signal paper backtest dashboard.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if not DASHBOARD_DIR.is_dir():
        sys.exit(f"Missing dashboard/ at {DASHBOARD_DIR}")
    print(f"Paper backtest dashboard: http://{args.host}:{args.port}/")
    print("Reuses backtest/engine.py. No live trading.")
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
