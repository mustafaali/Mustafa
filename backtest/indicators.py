"""Pure-Python indicator helpers (stdlib only).

Smoothing matches TradingView / Pine Wilder-style where noted so scores
track the Candle Signal indicator closely enough for paper replay.
"""

from __future__ import annotations

from typing import Iterable, List, Optional, Sequence


def _nan() -> float:
    return float("nan")


def is_num(x: float) -> bool:
    return x == x  # NaN != NaN


def ema(values: Sequence[float], length: int) -> List[float]:
    """Exponential moving average; seed with SMA of the first `length` values."""
    out = [_nan()] * len(values)
    if length <= 0 or len(values) < length:
        return out
    seed = sum(values[:length]) / length
    out[length - 1] = seed
    alpha = 2.0 / (length + 1)
    prev = seed
    for i in range(length, len(values)):
        prev = alpha * values[i] + (1 - alpha) * prev
        out[i] = prev
    return out


def rma(values: Sequence[float], length: int) -> List[float]:
    """Wilder's RMA (used by RSI, ATR, ADX in Pine)."""
    out = [_nan()] * len(values)
    if length <= 0 or len(values) < length:
        return out
    seed = sum(values[:length]) / length
    out[length - 1] = seed
    prev = seed
    for i in range(length, len(values)):
        prev = (prev * (length - 1) + values[i]) / length
        out[i] = prev
    return out


def sma(values: Sequence[float], length: int) -> List[float]:
    out = [_nan()] * len(values)
    if length <= 0:
        return out
    running = 0.0
    for i, v in enumerate(values):
        running += v
        if i >= length:
            running -= values[i - length]
        if i >= length - 1:
            out[i] = running / length
    return out


def rsi(closes: Sequence[float], length: int = 14) -> List[float]:
    n = len(closes)
    out = [_nan()] * n
    if n < length + 1:
        return out
    gains = [0.0] * n
    losses = [0.0] * n
    for i in range(1, n):
        d = closes[i] - closes[i - 1]
        gains[i] = max(d, 0.0)
        losses[i] = max(-d, 0.0)
    avg_gain = rma(gains, length)
    avg_loss = rma(losses, length)
    for i in range(n):
        if not is_num(avg_gain[i]) or not is_num(avg_loss[i]):
            continue
        if avg_loss[i] == 0:
            out[i] = 100.0
        else:
            rs = avg_gain[i] / avg_loss[i]
            out[i] = 100.0 - (100.0 / (1.0 + rs))
    return out


def true_range(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float]) -> List[float]:
    out = [_nan()] * len(closes)
    for i in range(len(closes)):
        if i == 0:
            out[i] = highs[i] - lows[i]
        else:
            out[i] = max(
                highs[i] - lows[i],
                abs(highs[i] - closes[i - 1]),
                abs(lows[i] - closes[i - 1]),
            )
    return out


def atr(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], length: int = 14) -> List[float]:
    return rma(true_range(highs, lows, closes), length)


def macd_hist(closes: Sequence[float], fast: int = 12, slow: int = 26, signal: int = 9) -> List[float]:
    ef = ema(closes, fast)
    es = ema(closes, slow)
    line = [_nan()] * len(closes)
    for i in range(len(closes)):
        if is_num(ef[i]) and is_num(es[i]):
            line[i] = ef[i] - es[i]
    # Pine seeds MACD signal from the first available MACD values; approximate with EMA on the line,
    # treating leading NaNs as gaps by only starting once slow EMA is ready.
    ready = [x if is_num(x) else 0.0 for x in line]
    # Zero-fill before readiness can bias early values; mark those NaN again after.
    sig = ema(ready, signal)
    hist = [_nan()] * len(closes)
    first = slow - 1
    for i in range(len(closes)):
        if i < first or not is_num(line[i]) or not is_num(sig[i]):
            continue
        # signal EMA was seeded including zeros; recompute signal only over valid MACD segment
        hist[i] = line[i] - sig[i]
    # Better: compute signal EMA only on the MACD line from first valid index
    valid_line = line[first:]
    if len(valid_line) >= signal:
        sig2 = ema(valid_line, signal)
        for j, h in enumerate(sig2):
            i = first + j
            if is_num(line[i]) and is_num(h):
                hist[i] = line[i] - h
    return hist


def dmi_adx(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    length: int = 14,
) -> tuple[List[float], List[float], List[float]]:
    """Return (di_plus, di_minus, adx) using Wilder smoothing (Pine ta.dmi)."""
    n = len(closes)
    di_plus = [_nan()] * n
    di_minus = [_nan()] * n
    adx = [_nan()] * n
    if n < length + 1:
        return di_plus, di_minus, adx

    up = [0.0] * n
    down = [0.0] * n
    tr = true_range(highs, lows, closes)
    for i in range(1, n):
        up_move = highs[i] - highs[i - 1]
        down_move = lows[i - 1] - lows[i]
        up[i] = up_move if up_move > down_move and up_move > 0 else 0.0
        down[i] = down_move if down_move > up_move and down_move > 0 else 0.0

    atr_v = rma(tr, length)
    up_r = rma(up, length)
    down_r = rma(down, length)
    dx = [_nan()] * n
    for i in range(n):
        if not (is_num(atr_v[i]) and is_num(up_r[i]) and is_num(down_r[i])) or atr_v[i] == 0:
            continue
        di_plus[i] = 100.0 * up_r[i] / atr_v[i]
        di_minus[i] = 100.0 * down_r[i] / atr_v[i]
        s = di_plus[i] + di_minus[i]
        dx[i] = 0.0 if s == 0 else 100.0 * abs(di_plus[i] - di_minus[i]) / s

    # ADX is RMA of DX; start once DX is available for `length` bars
    # Find first index where dx is numeric
    first_dx = next((i for i, v in enumerate(dx) if is_num(v)), None)
    if first_dx is None:
        return di_plus, di_minus, adx
    # Build contiguous dx series from first_dx; rma needs length samples
    dx_slice = [dx[i] if is_num(dx[i]) else 0.0 for i in range(n)]
    adx_raw = rma(dx_slice, length)
    for i in range(n):
        if i >= first_dx + length - 1 and is_num(adx_raw[i]) and is_num(dx[i]):
            adx[i] = adx_raw[i]
    return di_plus, di_minus, adx


def percent_rank(values: Sequence[float], length: int) -> List[float]:
    """Percentrank of the current value among the last `length` values (0..100)."""
    out = [_nan()] * len(values)
    for i in range(len(values)):
        if i + 1 < length or not is_num(values[i]):
            continue
        window = values[i - length + 1 : i + 1]
        if any(not is_num(v) for v in window):
            continue
        cur = values[i]
        below = sum(1 for v in window if v < cur)
        out[i] = 100.0 * below / (length - 1) if length > 1 else 50.0
    return out


def aggregate_htf(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    volumes: Sequence[float],
    factor: int,
) -> tuple[List[float], List[float], List[float], List[float], List[float]]:
    """Non-overlapping HTF bars; each chart bar maps to the last *completed* HTF bar."""
    n = len(closes)
    htf_o = [_nan()] * n
    htf_h = [_nan()] * n
    htf_l = [_nan()] * n
    htf_c = [_nan()] * n
    htf_v = [_nan()] * n
    if factor <= 1:
        return list(opens), list(highs), list(lows), list(closes), list(volumes)

    completed: list[tuple[float, float, float, float, float]] = []
    for start in range(0, n - (n % factor), factor):
        end = start + factor
        chunk_h = max(highs[start:end])
        chunk_l = min(lows[start:end])
        completed.append((opens[start], chunk_h, chunk_l, closes[end - 1], sum(volumes[start:end])))

    # At chart index i, use the previous completed HTF bar (lookahead-safe: HTF[1])
    for i in range(n):
        done = i // factor  # number of HTF bars that have fully closed by end of bar i
        # After HTF bar k completes at index (k+1)*factor - 1, available from next bar.
        # Number of completed HTF bars as of bar i: (i + 1) // factor
        n_done = (i + 1) // factor
        # Use previous completed => index n_done - 2 for [1], i.e. last fully closed before current forming
        # Pine: request.security(..., close[1]) on HTF — previous closed HTF candle.
        # While HTF bar is forming, close[1] is the prior completed one.
        # Completed count excluding the one currently forming:
        forming = i // factor
        prev_idx = forming - 1  # previous completed HTF index
        if prev_idx < 0 or prev_idx >= len(completed):
            continue
        o, h, l, c, v = completed[prev_idx]
        htf_o[i] = o
        htf_h[i] = h
        htf_l[i] = l
        htf_c[i] = c
        htf_v[i] = v
    return htf_o, htf_h, htf_l, htf_c, htf_v
