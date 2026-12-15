"""Replay OHLCV through Candle Signal scoring rules and measure paper trades.

Assumptions (paper only — no brokerage):
  - Entry at the signal bar's close (same as the Pine trade tracker).
  - On each later closed bar, stop is checked before targets (conservative).
  - Exit prices: stop, target 2, or the close of a bar that flips to an opposite setup.
  - After target 1, the trade stays open until stop or target 2 (no partial take-profit PnL).
  - Default fees/slippage are 0; optional fee_bps is applied on entry and exit notional in R terms.
  - Risk unit R = |entry - stop| at open; equity is cumulative R (start 0).
  - Higher-timeframe bias uses non-overlapping aggregates (default 4 bars = 1h→4h).
"""

from __future__ import annotations

import csv
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from .indicators import (
    atr,
    dmi_adx,
    ema,
    is_num,
    macd_hist,
    percent_rank,
    rsi,
    sma,
    aggregate_htf,
)


@dataclass
class BacktestConfig:
    score_threshold: int = 70
    block_high_vol: bool = True
    ema_fast: int = 20
    ema_mid: int = 50
    ema_slow: int = 200
    slope_len: int = 5
    rsi_len: int = 14
    rsi_ob: float = 75.0
    rsi_os: float = 25.0
    adx_len: int = 14
    adx_trend: float = 20.0
    vol_len: int = 20
    atr_len: int = 14
    atr_pct_len: int = 100
    high_vol_pct: float = 90.0
    stop_atr: float = 1.5
    t1_r: float = 1.5
    t2_r: float = 3.0
    htf_factor: int = 4  # chart bars per HTF bar (60→240)
    htf_ema_len: int = 50
    fee_bps: float = 0.0  # round-trip not applied; per side on notional ≈ fee_bps/10000 * price / R
    symbol: str = "FIXTURE:SAMPLE"
    timeframe: str = "60"


@dataclass
class Trade:
    side: str
    entry_i: int
    entry_time: str
    entry: float
    stop: float
    target_1: float
    target_2: float
    risk: float
    exit_i: Optional[int] = None
    exit_time: Optional[str] = None
    exit: Optional[float] = None
    status: str = "ACTIVE"
    r_multiple: Optional[float] = None
    long_score: int = 0
    short_score: int = 0


@dataclass
class BacktestResult:
    config: Dict[str, Any]
    bars: int
    trades: List[Dict[str, Any]]
    metrics: Dict[str, Any]
    equity: List[float]
    assumptions: List[str]


def load_ohlcv_csv(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with path.open(newline="") as f:
        reader = csv.DictReader(f)
        required = {"open", "high", "low", "close"}
        if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
            raise ValueError(f"{path} must have columns open,high,low,close[,volume,time]")
        for row in reader:
            rows.append(
                {
                    "time": row.get("time") or row.get("timestamp") or "",
                    "open": float(row["open"]),
                    "high": float(row["high"]),
                    "low": float(row["low"]),
                    "close": float(row["close"]),
                    "volume": float(row["volume"]) if row.get("volume") not in (None, "") else 0.0,
                }
            )
    if len(rows) < 50:
        raise ValueError(f"need at least 50 bars, got {len(rows)}")
    return rows


def _fee_r(price: float, risk: float, fee_bps: float) -> float:
    if risk <= 0 or fee_bps <= 0:
        return 0.0
    return (fee_bps / 10000.0) * price / risk


def run_backtest(bars: Sequence[Dict[str, Any]], cfg: Optional[BacktestConfig] = None) -> BacktestResult:
    cfg = cfg or BacktestConfig()
    n = len(bars)
    opens = [b["open"] for b in bars]
    highs = [b["high"] for b in bars]
    lows = [b["low"] for b in bars]
    closes = [b["close"] for b in bars]
    volumes = [b["volume"] for b in bars]
    times = [str(b.get("time") or i) for i, b in enumerate(bars)]

    ema_f = ema(closes, cfg.ema_fast)
    ema_m = ema(closes, cfg.ema_mid)
    ema_s = ema(closes, cfg.ema_slow)
    rsi_v = rsi(closes, cfg.rsi_len)
    macd_h = macd_hist(closes)
    di_p, di_m, adx_v = dmi_adx(highs, lows, closes, cfg.adx_len)
    atr_v = atr(highs, lows, closes, cfg.atr_len)
    atr_pct = percent_rank(atr_v, cfg.atr_pct_len)
    vol_avg = sma(volumes, cfg.vol_len)

    _, _, _, htf_c, _ = aggregate_htf(opens, highs, lows, closes, volumes, cfg.htf_factor)
    # HTF EMA on the series of completed HTF closes (sparse). Build dense series of last known HTF close.
    htf_close_series = [htf_c[i] if is_num(htf_c[i]) else float("nan") for i in range(n)]
    # Compute EMA on non-nan HTF closes in order of unique HTF bars
    unique_htf: List[float] = []
    unique_map = [-1] * n
    last_u = None
    for i in range(n):
        if is_num(htf_close_series[i]):
            if last_u is None or htf_close_series[i] != unique_htf[last_u] or (i > 0 and (i // cfg.htf_factor) != ((i - 1) // cfg.htf_factor)):
                # new HTF value when forming index advances
                forming = i // cfg.htf_factor
                prev_forming = (i - 1) // cfg.htf_factor if i else -1
                if not unique_htf or forming != prev_forming:
                    unique_htf.append(htf_close_series[i])
                    last_u = len(unique_htf) - 1
                else:
                    unique_htf[last_u] = htf_close_series[i]
            unique_map[i] = last_u if last_u is not None else -1
    htf_ema_u = ema(unique_htf, cfg.htf_ema_len) if unique_htf else []

    def htf_bias_at(i: int) -> int:
        """1 UP, -1 DOWN, 0 FLAT/N/A."""
        if cfg.htf_factor <= 1:
            return 0
        u = unique_map[i]
        if u < 0 or u >= len(htf_ema_u) or not is_num(htf_ema_u[u]):
            return 0
        c = unique_htf[u]
        e = htf_ema_u[u]
        if c > e:
            return 1
        if c < e:
            return -1
        return 0

    long_scores = [0] * n
    short_scores = [0] * n
    regimes = ["RANGE"] * n

    for i in range(n):
        if not all(
            is_num(x)
            for x in (
                ema_f[i],
                ema_m[i],
                ema_s[i],
                rsi_v[i],
                macd_h[i],
                di_p[i],
                di_m[i],
                adx_v[i],
                atr_v[i],
                atr_pct[i],
                vol_avg[i],
            )
        ):
            continue
        if i < cfg.slope_len or not is_num(ema_s[i - cfg.slope_len]):
            continue

        rel_vol = volumes[i] / vol_avg[i] if vol_avg[i] > 0 else 0.0
        bull = closes[i] > opens[i]
        bear = closes[i] < opens[i]
        macd_rising = is_num(macd_h[i - 1]) and macd_h[i] > macd_h[i - 1]
        macd_falling = is_num(macd_h[i - 1]) and macd_h[i] < macd_h[i - 1]
        hb = htf_bias_at(i)

        l_trend = (7 if ema_f[i] > ema_m[i] else 0) + (7 if ema_m[i] > ema_s[i] else 0) + (6 if closes[i] > ema_f[i] else 0)
        s_trend = (7 if ema_f[i] < ema_m[i] else 0) + (7 if ema_m[i] < ema_s[i] else 0) + (6 if closes[i] < ema_f[i] else 0)

        l_mom = (4 if rsi_v[i] >= cfg.rsi_ob else 10 if rsi_v[i] > 50 else 0)
        l_mom += (5 if macd_h[i] > 0 else 0) + (5 if macd_rising else 0)
        s_mom = (4 if rsi_v[i] <= cfg.rsi_os else 10 if rsi_v[i] < 50 else 0)
        s_mom += (5 if macd_h[i] < 0 else 0) + (5 if macd_falling else 0)

        l_str = (10 if di_p[i] > di_m[i] else 0) + (10 if di_p[i] > di_m[i] and adx_v[i] >= cfg.adx_trend else 0)
        s_str = (10 if di_m[i] > di_p[i] else 0) + (10 if di_m[i] > di_p[i] and adx_v[i] >= cfg.adx_trend else 0)

        l_vol = 20 if bull and rel_vol >= 1.5 else 12 if bull and rel_vol >= 1.0 else 6 if bull else 0
        s_vol = 20 if bear and rel_vol >= 1.5 else 12 if bear and rel_vol >= 1.0 else 6 if bear else 0

        l_htf = 20 if hb == 1 else 10 if hb == 0 else 0
        s_htf = 20 if hb == -1 else 10 if hb == 0 else 0

        long_scores[i] = l_trend + l_mom + l_str + l_vol + l_htf
        short_scores[i] = s_trend + s_mom + s_str + s_vol + s_htf

        high_vol = atr_pct[i] >= cfg.high_vol_pct
        trend_up = closes[i] > ema_s[i] and ema_s[i] > ema_s[i - cfg.slope_len] and adx_v[i] >= cfg.adx_trend
        trend_down = closes[i] < ema_s[i] and ema_s[i] < ema_s[i - cfg.slope_len] and adx_v[i] >= cfg.adx_trend
        regimes[i] = (
            "HIGH_VOLATILITY"
            if high_vol
            else "TREND_UP"
            if trend_up
            else "TREND_DOWN"
            if trend_down
            else "RANGE"
        )

    trades: List[Trade] = []
    open_trade: Optional[Trade] = None

    def close_trade(t: Trade, i: int, price: float, status: str) -> None:
        t.exit_i = i
        t.exit_time = times[i]
        t.exit = price
        t.status = status
        raw = (price - t.entry) / t.risk if t.side == "LONG" else (t.entry - price) / t.risk
        fee = _fee_r(t.entry, t.risk, cfg.fee_bps) + _fee_r(price, t.risk, cfg.fee_bps)
        t.r_multiple = raw - fee
        trades.append(t)

    for i in range(n):
        if long_scores[i] == 0 and short_scores[i] == 0 and open_trade is None:
            # warm-up: indicators not ready
            if not is_num(atr_v[i]):
                continue

        # 1) Update open trade with this bar (skip the entry bar itself)
        if open_trade is not None and i > open_trade.entry_i:
            t = open_trade
            if t.side == "LONG":
                if lows[i] <= t.stop:
                    status = "STOPPED_AFTER_T1" if t.status == "TARGET_1_HIT" else "STOPPED"
                    close_trade(t, i, t.stop, status)
                    open_trade = None
                elif highs[i] >= t.target_2:
                    close_trade(t, i, t.target_2, "TARGET_2_HIT")
                    open_trade = None
                elif highs[i] >= t.target_1 and t.status == "ACTIVE":
                    t.status = "TARGET_1_HIT"
            else:
                if highs[i] >= t.stop:
                    status = "STOPPED_AFTER_T1" if t.status == "TARGET_1_HIT" else "STOPPED"
                    close_trade(t, i, t.stop, status)
                    open_trade = None
                elif lows[i] <= t.target_2:
                    close_trade(t, i, t.target_2, "TARGET_2_HIT")
                    open_trade = None
                elif lows[i] <= t.target_1 and t.status == "ACTIVE":
                    t.status = "TARGET_1_HIT"

        # 2) Setups on closed bar (need prior score)
        if i == 0 or i >= n - 1 or not is_num(atr_v[i]) or atr_v[i] <= 0:
            # no new setups on the final bar (nothing left to manage)
            continue
        if long_scores[i] == 0 and short_scores[i] == 0:
            # still warming if both zero and mid EMA not ready
            if not is_num(ema_m[i]):
                continue

        regime = regimes[i]
        long_cond = (
            long_scores[i] >= cfg.score_threshold
            and long_scores[i - 1] < cfg.score_threshold
            and regime != "TREND_DOWN"
            and not (cfg.block_high_vol and regime == "HIGH_VOLATILITY")
        )
        short_cond = (
            short_scores[i] >= cfg.score_threshold
            and short_scores[i - 1] < cfg.score_threshold
            and regime != "TREND_UP"
            and not (cfg.block_high_vol and regime == "HIGH_VOLATILITY")
        )
        long_sig = long_cond and not short_cond
        short_sig = short_cond and not long_cond

        if long_sig and (open_trade is None or open_trade.side != "LONG"):
            if open_trade is not None:
                close_trade(open_trade, i, closes[i], "FLIPPED")
                open_trade = None
            entry = closes[i]
            stop = entry - cfg.stop_atr * atr_v[i]
            risk = entry - stop
            open_trade = Trade(
                side="LONG",
                entry_i=i,
                entry_time=times[i],
                entry=entry,
                stop=stop,
                target_1=entry + cfg.t1_r * risk,
                target_2=entry + cfg.t2_r * risk,
                risk=risk,
                long_score=long_scores[i],
                short_score=short_scores[i],
            )
        elif short_sig and (open_trade is None or open_trade.side != "SHORT"):
            if open_trade is not None:
                close_trade(open_trade, i, closes[i], "FLIPPED")
                open_trade = None
            entry = closes[i]
            stop = entry + cfg.stop_atr * atr_v[i]
            risk = stop - entry
            open_trade = Trade(
                side="SHORT",
                entry_i=i,
                entry_time=times[i],
                entry=entry,
                stop=stop,
                target_1=entry - cfg.t1_r * risk,
                target_2=entry - cfg.t2_r * risk,
                risk=risk,
                long_score=long_scores[i],
                short_score=short_scores[i],
            )

    # Force-close any open trade at last bar close (marked END_OF_DATA)
    if open_trade is not None:
        close_trade(open_trade, n - 1, closes[n - 1], "END_OF_DATA")
        open_trade = None

    equity = [0.0]
    for t in trades:
        equity.append(equity[-1] + (t.r_multiple or 0.0))

    metrics = compute_metrics(trades, equity)
    assumptions = [
        "Entry at signal-bar close (matches Pine tracker).",
        "Stop checked before targets on each later closed bar.",
        "PnL in R multiples; equity starts at 0R and adds each closed trade's R.",
        f"Fees: {cfg.fee_bps} bps per side (0 = none).",
        "No partial exits: T1 does not realize PnL; exit is stop, T2, flip, or end of data.",
        "Deterministic rule-based scores only (no LLM in the loop).",
        f"HTF bias from {cfg.htf_factor}:1 bar aggregates vs EMA{cfg.htf_ema_len}.",
        "Paper only — no live orders or brokerage APIs.",
    ]
    return BacktestResult(
        config=asdict(cfg),
        bars=n,
        trades=[asdict(t) for t in trades],
        metrics=metrics,
        equity=equity,
        assumptions=assumptions,
    )


def compute_metrics(trades: List[Trade], equity: List[float]) -> Dict[str, Any]:
    closed = [t for t in trades if t.r_multiple is not None]
    n = len(closed)
    if n == 0:
        return {
            "trades": 0,
            "wins": 0,
            "losses": 0,
            "win_rate": None,
            "avg_r": None,
            "total_r": 0.0,
            "profit_factor": None,
            "max_drawdown_r": 0.0,
            "equity_end_r": 0.0,
            "equity_peak_r": 0.0,
            "by_status": {},
        }
    rs = [t.r_multiple for t in closed if t.r_multiple is not None]
    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r <= 0]
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    peak = equity[0]
    max_dd = 0.0
    for e in equity:
        peak = max(peak, e)
        max_dd = max(max_dd, peak - e)
    by_status: Dict[str, int] = {}
    for t in closed:
        by_status[t.status] = by_status.get(t.status, 0) + 1
    return {
        "trades": n,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": round(len(wins) / n, 4),
        "avg_r": round(sum(rs) / n, 4),
        "total_r": round(sum(rs), 4),
        "profit_factor": round(gross_win / gross_loss, 4) if gross_loss > 0 else None,
        "max_drawdown_r": round(max_dd, 4),
        "equity_end_r": round(equity[-1], 4),
        "equity_peak_r": round(max(equity), 4),
        "by_status": by_status,
    }


def format_report(result: BacktestResult) -> str:
    m = result.metrics
    lines = [
        "Candle Signal paper backtest",
        "============================",
        f"Symbol: {result.config.get('symbol')}  TF: {result.config.get('timeframe')}  Bars: {result.bars}",
        f"Threshold: {result.config.get('score_threshold')}  Stop: {result.config.get('stop_atr')}×ATR  "
        f"T1/T2: {result.config.get('t1_r')}R / {result.config.get('t2_r')}R",
        "",
        "Results",
        "-------",
        f"Trades:        {m['trades']}",
        f"Wins / Losses: {m['wins']} / {m['losses']}",
        f"Win rate:      {m['win_rate'] if m['win_rate'] is not None else 'n/a'}",
        f"Avg R:         {m['avg_r'] if m['avg_r'] is not None else 'n/a'}",
        f"Total R:       {m['total_r']}",
        f"Profit factor: {m['profit_factor'] if m['profit_factor'] is not None else 'n/a'}",
        f"Max drawdown:  {m['max_drawdown_r']} R",
        f"Equity end:    {m['equity_end_r']} R  (peak {m['equity_peak_r']} R)",
        f"By status:     {m.get('by_status') or '{}'}",
        "",
        "Assumptions",
        "-----------",
    ]
    for a in result.assumptions:
        lines.append(f"- {a}")
    if result.trades:
        lines.extend(["", "Trades (first 20)", "-----------------"])
        for t in result.trades[:20]:
            lines.append(
                f"  {t['side']:<5} entry={t['entry']:.2f} exit={t['exit']:.2f} "
                f"R={t['r_multiple']:.2f}  {t['status']}  @{t['entry_time']} → {t['exit_time']}"
            )
        if len(result.trades) > 20:
            lines.append(f"  … {len(result.trades) - 20} more")
    return "\n".join(lines) + "\n"


def result_to_json(result: BacktestResult) -> str:
    return json.dumps(
        {
            "config": result.config,
            "bars": result.bars,
            "metrics": result.metrics,
            "equity": result.equity,
            "trades": result.trades,
            "assumptions": result.assumptions,
        },
        indent=2,
    )
