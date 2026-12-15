"""Backtest harness tests. Standard library only:

    python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
import sys

sys.path.insert(0, str(ROOT))

from backtest.engine import (  # noqa: E402
    BacktestConfig,
    compute_metrics,
    format_report,
    load_ohlcv_csv,
    run_backtest,
)
from backtest.indicators import ema, rsi  # noqa: E402
from backtest.engine import Trade  # noqa: E402

FIXTURE = ROOT / "examples" / "fixtures" / "sample_ohlcv.csv"


class TestIndicators(unittest.TestCase):
    def test_ema_constant(self):
        vals = [10.0] * 30
        out = ema(vals, 10)
        self.assertAlmostEqual(out[-1], 10.0, places=6)

    def test_rsi_flat_is_near_neutral_or_defined(self):
        # flat after a rise: RSI should be defined
        closes = [float(i) for i in range(1, 40)]
        out = rsi(closes, 14)
        self.assertTrue(out[-1] == out[-1])  # not NaN
        self.assertGreater(out[-1], 50)


class TestFixtureBacktest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bars = load_ohlcv_csv(FIXTURE)
        cls.result = run_backtest(cls.bars, BacktestConfig(symbol="FIXTURE:SAMPLE", timeframe="60"))

    def test_fixture_exists_and_has_bars(self):
        self.assertTrue(FIXTURE.is_file())
        # Wider history for strategy work: at least ~6 months of 1h bars
        self.assertGreaterEqual(len(self.bars), 4000)
        self.assertTrue((ROOT / "examples" / "fixtures" / "sample_ohlcv.SOURCE.md").is_file())

    def test_produces_trades_and_metrics(self):
        m = self.result.metrics
        self.assertGreaterEqual(m["trades"], 1)
        self.assertIn("win_rate", m)
        self.assertIn("avg_r", m)
        self.assertIn("max_drawdown_r", m)
        self.assertIn("profit_factor", m)
        self.assertIn("equity_end_r", m)
        self.assertEqual(len(self.result.equity), m["trades"] + 1)

    def test_deterministic(self):
        again = run_backtest(self.bars, BacktestConfig(symbol="FIXTURE:SAMPLE", timeframe="60"))
        self.assertEqual(self.result.metrics, again.metrics)
        self.assertEqual(self.result.trades, again.trades)

    def test_report_mentions_paper(self):
        text = format_report(self.result)
        self.assertIn("paper", text.lower())
        self.assertIn("Win rate", text)
        self.assertIn("Max drawdown", text)

    def test_scores_cross_threshold_on_entries(self):
        for t in self.result.trades:
            if t["side"] == "LONG":
                self.assertGreaterEqual(t["long_score"], 70)
            else:
                self.assertGreaterEqual(t["short_score"], 70)


class TestMetrics(unittest.TestCase):
    def test_empty(self):
        m = compute_metrics([], [0.0])
        self.assertEqual(m["trades"], 0)
        self.assertIsNone(m["win_rate"])

    def test_drawdown(self):
        trades = [
            Trade("LONG", 0, "", 100, 90, 115, 130, 10, 1, "", 130, "TARGET_2_HIT", 3.0),
            Trade("LONG", 2, "", 100, 90, 115, 130, 10, 3, "", 90, "STOPPED", -1.0),
        ]
        equity = [0.0, 3.0, 2.0]
        m = compute_metrics(trades, equity)
        self.assertEqual(m["trades"], 2)
        self.assertEqual(m["wins"], 1)
        self.assertEqual(m["max_drawdown_r"], 1.0)
        self.assertAlmostEqual(m["profit_factor"], 3.0)


class TestCliModule(unittest.TestCase):
    def test_run_backtest_script_imports(self):
        path = ROOT / "examples" / "run_backtest.py"
        self.assertTrue(path.is_file())
        # smoke: load as text for default csv reference
        src = path.read_text()
        self.assertIn("sample_ohlcv.csv", src)
        self.assertIn("run_backtest", src)


if __name__ == "__main__":
    unittest.main()
