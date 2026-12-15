#!/usr/bin/env python3
"""
Refresh examples/fixtures/sample_ohlcv.csv from Yahoo Finance public BTC-USD 1h data.

  python3 examples/fetch_sample_ohlcv.py
  python3 examples/fetch_sample_ohlcv.py --range 1y

Stdlib only. Paper fixtures only — not a live trading feed.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "examples" / "fixtures" / "sample_ohlcv.csv"
META = ROOT / "examples" / "fixtures" / "sample_ohlcv.SOURCE.md"
SYMBOL = "BTC-USD"


def fetch_yahoo(symbol: str, interval: str, range_: str) -> list[dict]:
    url = "https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(symbol) + "?" + urllib.parse.urlencode(
        {"interval": interval, "range": range_}
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 candle-signal-backtest/1.0"})
    with urllib.request.urlopen(req, timeout=90) as resp:
        payload = json.loads(resp.read().decode())
    err = (payload.get("chart") or {}).get("error")
    if err:
        raise RuntimeError(err)
    result = (payload.get("chart") or {}).get("result") or [None]
    result = result[0]
    if not result:
        raise RuntimeError("Yahoo returned no chart result")
    ts = result["timestamp"]
    q = result["indicators"]["quote"][0]
    now = datetime.now(timezone.utc).timestamp()
    rows: list[dict] = []
    for i, t in enumerate(ts):
        o, h, l, c, v = q["open"][i], q["high"][i], q["low"][i], q["close"][i], q["volume"][i]
        if None in (o, h, l, c):
            continue
        if t + 3600 > now + 60:  # drop forming hour
            continue
        rows.append(
            {
                "time": datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "open": round(float(o), 2),
                "high": round(float(h), 2),
                "low": round(float(l), 2),
                "close": round(float(c), 2),
                "volume": round(float(v or 0.0), 8),
            }
        )
    return rows


def write_meta(rows: list[dict], range_: str) -> None:
    fetched = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    META.write_text(
        f"""# sample_ohlcv.csv source

- **Symbol:** {SYMBOL} (Yahoo Finance crypto chart)
- **Interval:** 1 hour (`interval=1h`)
- **Source:** Yahoo Finance public chart API  
  `https://query1.finance.yahoo.com/v8/finance/chart/{SYMBOL}`
- **Range requested:** `{range_}`
- **Fetched (UTC):** {fetched}
- **Bars written:** {len(rows)}
- **UTC range:** {rows[0]['time']} → {rows[-1]['time']}
- **Assumptions:** Spot-style Yahoo BTC-USD hourly OHLC; volume as provided by Yahoo; incomplete/forming last hour dropped; no fees/slippage in the CSV. For paper backtests only — not a brokerage feed.

Regenerate from repo root:

```bash
python3 examples/fetch_sample_ohlcv.py --range {range_}
```
"""
    )


def main() -> None:
    p = argparse.ArgumentParser(description="Fetch wider sample OHLCV fixture for paper backtests.")
    p.add_argument("--range", default="1y", help="Yahoo range string, e.g. 6mo, 1y, 2y")
    p.add_argument("--min-bars", type=int, default=4000)
    args = p.parse_args()
    rows = fetch_yahoo(SYMBOL, "1h", args.range)
    if len(rows) < args.min_bars:
        sys.exit(f"expected at least {args.min_bars} bars, got {len(rows)}")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["time", "open", "high", "low", "close", "volume"])
        w.writeheader()
        w.writerows(rows)
    write_meta(rows, args.range)
    print(f"Wrote {len(rows)} bars to {OUT.relative_to(ROOT)}")
    print(f"UTC range: {rows[0]['time']} → {rows[-1]['time']}")


if __name__ == "__main__":
    main()
