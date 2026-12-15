#!/usr/bin/env python3
"""
Webhook receiver for Candle Signal Indicator packets.

TradingView sends one JSON packet per closed candle to this server. The server
checks it and saves it to disk, where the signal agent (examples/signal_agent.py,
Codex, an n8n flow or your own bot) can read it:

    packets/latest.json                       newest packet from any chart
    packets/latest/<SYMBOL>_<TF>.json         newest packet per chart
    packets/history.jsonl                     every packet, one per line

Standard library only. No installs.

Usage:
    python3 examples/webhook_receiver.py --port 8080 --token CHANGE_ME

TradingView only sends webhooks to ports 80/443 over HTTPS, so expose it, e.g.:
    cloudflared tunnel --url http://localhost:8080
and use  https://<your-tunnel>/webhook?token=CHANGE_ME  as the alert's webhook URL.
"""

from __future__ import annotations

import argparse
import hmac
import json
import re
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

SCHEMA = "candle-signal/v1"
MAX_BODY = 64 * 1024


def safe_name(text: str) -> str:
    """Turn 'BINANCE:BTCUSDT.P_60' into a safe file name."""
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text)[:80] or "unknown"


def save_packet(out_dir: Path, packet: dict) -> Path:
    """Write the packet to latest.json, latest/<chart>.json and history.jsonl. Returns the per-chart path."""
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "latest").mkdir(exist_ok=True)
    chart = safe_name(f"{packet.get('symbol', 'unknown')}_{packet.get('timeframe', 'na')}")
    text = json.dumps(packet, indent=2)
    (out_dir / "latest.json").write_text(text)
    per_chart = out_dir / "latest" / f"{chart}.json"
    per_chart.write_text(text)
    with (out_dir / "history.jsonl").open("a") as f:
        f.write(json.dumps(packet, separators=(",", ":")) + "\n")
    return per_chart


class Handler(BaseHTTPRequestHandler):
    out_dir: Path = Path("packets")
    token: str = ""
    quiet: bool = False

    def _reply(self, code: int, message: str) -> None:
        body = json.dumps({"ok": code == 200, "message": message}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 (http.server naming)
        if urlparse(self.path).path == "/health":
            self._reply(200, "Candle Signal Indicator receiver is running")
        else:
            self._reply(404, "not found")

    def do_POST(self) -> None:  # noqa: N802
        url = urlparse(self.path)
        if url.path != "/webhook":
            return self._reply(404, "not found")
        if self.token:
            given = parse_qs(url.query).get("token", [""])[0]
            if not hmac.compare_digest(given, self.token):
                return self._reply(401, "bad token")

        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY:
            return self._reply(400, "empty or oversized body")
        raw = self.rfile.read(length)

        try:
            packet = json.loads(raw)
        except json.JSONDecodeError:
            return self._reply(400, "body is not valid JSON")
        if not isinstance(packet, dict) or packet.get("schema") != SCHEMA:
            return self._reply(400, f"expected schema {SCHEMA}")

        packet["_received_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        save_packet(self.out_dir, packet)

        if not self.quiet:
            print(f"[{packet['_received_at']}] {packet.get('event', '?'):<13} {packet.get('state_code', '')}")
        self._reply(200, "saved")

    def log_message(self, *args) -> None:  # keep the console clean
        pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Receive Candle Signal Indicator packets from TradingView.")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--token", default="", help="shared secret expected as ?token=... in the webhook URL")
    parser.add_argument("--out", default="packets", help="folder where packets are saved")
    args = parser.parse_args()

    Handler.out_dir = Path(args.out)
    Handler.token = args.token
    if not args.token:
        print("WARNING: no --token set. Anyone who finds your URL can post packets.")
    print(f"Listening on http://{args.host}:{args.port}/webhook  (saving to {Handler.out_dir.resolve()})")
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
# Writes packets under packets/. Does not connect to a broker.
