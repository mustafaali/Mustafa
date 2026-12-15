"""Deterministic paper backtest for Candle Signal scoring rules."""

from .engine import BacktestConfig, BacktestResult, run_backtest

__all__ = ["BacktestConfig", "BacktestResult", "run_backtest"]
