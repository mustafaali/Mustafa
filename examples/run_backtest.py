#!/usr/bin/env python3
"""
One-command paper backtest for Candle Signal rules.

  python3 examples/run_backtest.py

Uses examples/fixtures/sample_ohlcv.csv by default. Stdlib only. No live trading.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backtest.engine import (  # noqa: E402
    BacktestConfig,
    format_report,
    load_ohlcv_csv,
    result_to_json,
    run_backtest,
)

DEFAULT_CSV = ROOT / "examples" / "fixtures" / "sample_ohlcv.csv"


def main() -> None:
    p = argparse.ArgumentParser(description="Paper backtest Candle Signal scoring rules on OHLCV CSV.")
    p.add_argument("--csv", type=Path, default=DEFAULT_CSV, help="OHLCV CSV with open,high,low,close[,volume,time]")
    p.add_argument("--symbol", default="FIXTURE:SAMPLE")
    p.add_argument("--timeframe", default="60")
    p.add_argument("--threshold", type=int, default=70)
    p.add_argument("--htf-factor", type=int, default=4, help="chart bars per higher-timeframe bar")
    p.add_argument("--fee-bps", type=float, default=0.0, help="fee per side in basis points of price")
    p.add_argument("--allow-high-vol", action="store_true", help="allow setups in HIGH_VOLATILITY regime")
    p.add_argument("--json-out", type=Path, default=None, help="optional path to write full JSON report")
    args = p.parse_args()

    if not args.csv.is_file():
        sys.exit(f"CSV not found: {args.csv}")

    cfg = BacktestConfig(
        score_threshold=args.threshold,
        block_high_vol=not args.allow_high_vol,
        htf_factor=args.htf_factor,
        fee_bps=args.fee_bps,
        symbol=args.symbol,
        timeframe=args.timeframe,
    )
    bars = load_ohlcv_csv(args.csv)
    result = run_backtest(bars, cfg)
    print(format_report(result), end="")
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(result_to_json(result))
        print(f"Wrote {args.json_out}")


if __name__ == "__main__":
    main()
