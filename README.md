# Candle Signal (paper only)

TradingView closed-candle JSON → local webhook → LLM signal stack for **paper trading**.

This repository adapts the MIT upstream [tradingview-indicator-for-GPT-6.3-ASTRA](https://github.com/roan-maverick/tradingview-indicator-for-GPT-6.3-ASTRA) (see [NOTICE](NOTICE)). Marketing “GPT-6.3 Astra” labels are renamed here to **Candle Signal**. Packet schema: `candle-signal/v1`.

**Paper only.** Nothing here places live orders or talks to a brokerage. The human makes the final call.

```
 TradingView chart                 Local stack                         You
 ┌───────────────────┐  webhook   ┌──────────────────────────┐    ┌──────────────┐
 │  Candle Signal    │ ─────────► │ webhook_receiver.py      │ ─► │ signal:      │
 │  Indicator closes │  JSON per  │ → packets/               │    │ LONG / SHORT │
 │  a candle, builds │  candle    │ signal_agent.py → LLM    │    │ WAIT / SKIP  │
 │  a packet         │            │ → signals/               │    │ entry, stop, │
 └───────────────────┘            └──────────────────────────┘    │ targets, why │
                                                                  └──────────────┘
```

---

## What you get

1. **Pine Script v6 indicator** ([candle-signal-indicator.pine](candle-signal-indicator.pine)) — body/wicks/pattern, last 5 candles, regime, EMAs, RSI/MACD/ADX, volume/ATR, structure, PDH/PDL/VWAP, long/short scores 0–100 (fire ~70), entry + ATR stop + 1.5R/3R targets, `alert()` JSON webhook.
2. **Webhook receiver** ([examples/webhook_receiver.py](examples/webhook_receiver.py)) — accepts TradingView alert JSON, stores packets, no third-party installs.
3. **Signal agent** ([examples/signal_agent.py](examples/signal_agent.py) + [agent/SIGNAL_PROMPT.md](agent/SIGNAL_PROMPT.md)) — returns LONG / SHORT / WAIT / SKIP with entry, stop, targets, size, invalidation, failure reasons via OpenAI Responses API (`OPENAI_API_KEY`).
4. **Sample packet** ([examples/sample_packet.json](examples/sample_packet.json)) for dry-run without TradingView.
5. **Paper backtest** ([examples/run_backtest.py](examples/run_backtest.py) + [backtest/](backtest/)) — deterministic replay of the indicator scoring rules on OHLCV (no LLM, no live orders).
6. **Backtest dashboard** ([examples/dashboard_server.py](examples/dashboard_server.py) + [dashboard/](dashboard/)) — local web UI for metrics, equity curve, and trades.

Full field list: [docs/PACKET_SCHEMA.md](docs/PACKET_SCHEMA.md) · Rules: [docs/SPECIFICATION.md](docs/SPECIFICATION.md)

---

## Quick start (paper)

### 1. Add the indicator on TradingView

1. Copy all of [candle-signal-indicator.pine](candle-signal-indicator.pine).
2. TradingView → **Pine Editor** → paste → **Save** → **Add to chart**.

### 2. Run the webhook receiver locally

```bash
git clone https://github.com/mustafaali/Mustafa.git
cd Mustafa

python3 examples/webhook_receiver.py --port 8080 --token YOUR_SECRET
```

Expose HTTPS (TradingView requires it), for example:

```bash
cloudflared tunnel --url http://localhost:8080
```

Webhook URL for the alert:

```
https://<your-tunnel-address>/webhook?token=YOUR_SECRET
```

Packets land in `packets/latest.json`, `packets/latest/<SYMBOL>_<TF>.json`, and `packets/history.jsonl`.

### 3. Create one TradingView alert

1. Alert condition: **Candle Signal Indicator** → **Any alert() function call**.
2. Notifications: enable **Webhook URL** and paste the URL from step 2.
3. Leave the message box alone — the indicator writes the JSON itself.

Webhook alerts need a paid TradingView plan with 2FA.

### 4. Get a signal (LLM or dry-run)

**Dry-run (no API key)** — prints the request body that would go to the model:

```bash
python3 examples/signal_agent.py --packet examples/sample_packet.json --dry-run
```

**One packet via OpenAI API:**

```bash
export OPENAI_API_KEY=sk-...
# optional: export SIGNAL_MODEL=gpt-4.1
python3 examples/signal_agent.py --packet packets/latest.json
```

**Auto-poll new packets** (paper path; still no orders):

```bash
python3 examples/signal_agent.py --watch --events-only
```

Signals are written to `signals/latest.json` and `signals/history.jsonl`.

You can also paste a packet into ChatGPT / Codex with the prompt block in [agent/SIGNAL_PROMPT.md](agent/SIGNAL_PROMPT.md).

---

## Dry-run without TradingView

End-to-end path using only the sample packet:

```bash
# 1. Start receiver (optional: prove webhook storage)
python3 examples/webhook_receiver.py --port 8080 --token paper

# 2. In another shell, POST the sample packet
curl -sS -X POST "http://127.0.0.1:8080/webhook?token=paper" \
  -H "Content-Type: application/json" \
  --data-binary @examples/sample_packet.json

# 3. Build the LLM request without calling the API
python3 examples/signal_agent.py --packet packets/latest.json --dry-run
```

---

## Example signal shape

See [examples/sample_signal.json](examples/sample_signal.json):

```json
{
  "decision": "LONG",
  "confidence": 71,
  "entry": 104602.7,
  "stop": 103684.1,
  "target_1": 105980.6,
  "target_2": 107358.5,
  "invalidation": "A 1h close back below 104420.0 …",
  "why_this_could_fail": "Low volume breakouts often get retested…"
}
```

Illustrative only — not live market data or a real trade.

---

## Scores (brief)

Five factors × 20 points = 100. A **setup** fires when a score crosses **70** on a closed candle and the regime does not fight it. While a trade is open, same-direction repeats are ignored. Details: [docs/SPECIFICATION.md](docs/SPECIFICATION.md).

---

## Paper backtest

Measure the **rule-based** long/short scores and ATR risk map on historical (or fixture) OHLCV before any real money. This path does **not** call an LLM and does **not** place orders.

### One command (sample fixture)

```bash
python3 examples/run_backtest.py
```

Default input: [examples/fixtures/sample_ohlcv.csv](examples/fixtures/sample_ohlcv.csv) — **BTC-USD 1h** from Yahoo Finance (~12 months). Source notes: [examples/fixtures/sample_ohlcv.SOURCE.md](examples/fixtures/sample_ohlcv.SOURCE.md). Refresh with:

```bash
python3 examples/fetch_sample_ohlcv.py --range 1y
```

Optional JSON dump:

```bash
python3 examples/run_backtest.py --json-out /tmp/backtest_report.json
```

### Sample fixture window (default)

| Field | Value |
|---|---|
| Symbol / TF | BTC-USD · 60 (1h) |
| Bars | 8759 |
| UTC range | 2025-12-15T13:00:00Z → 2026-12-15T12:00:00Z |

### Sample fixture results (re-run to confirm)

| Metric | Value |
|---|---|
| Trades | 304 |
| Win rate | 24.67% |
| Avg R | −0.001 |
| Total R | −0.30 |
| Profit factor | 0.999 |
| Max drawdown | 19.0 R |
| Equity end | −0.30 R |

### Assumptions

- Entry at the **signal bar close** (same as the Pine trade tracker).
- On later bars, **stop is checked before targets** (conservative).
- PnL in **R multiples**; equity starts at 0R.
- Default **fees/slippage = 0** (`--fee-bps` to stress-test).
- No partial take-profit: T1 is status only; exit is stop, T2, opposite flip, or end of data.
- Higher-timeframe bias from `--htf-factor` aggregates (default 4 = 1h→4h).

### Your own data

CSV columns: `time,open,high,low,close,volume` (`time`/`volume` optional but recommended). Drop any CSV under `examples/fixtures/` (or pass `--csv`) and point the CLI/dashboard at it.

```bash
python3 examples/run_backtest.py \
  --csv path/to/ohlcv.csv \
  --symbol BTC-USD \
  --timeframe 60 \
  --threshold 70 \
  --htf-factor 4 \
  --fee-bps 2
```

On the dashboard, the CSV dropdown lists the default fixture; for another file, run the CLI with `--csv` or place a file in-repo and POST `/api/run` with that relative path.

“Paper” means analysis only: use these numbers to decide whether the rules deserve more work, not as a green light for live size.

### Web dashboard

One command:

```bash
python3 examples/dashboard_server.py
```

Open **http://127.0.0.1:8765/** — summary metrics, equity curve, and trade list. Click **Run backtest** to recompute (defaults to the sample fixture). Last run is saved under `backtest_results/` (gitignored).

Optional: `--host 0.0.0.0 --port 8765` if you need another bind address.

---

## Repository layout

```
├── candle-signal-indicator.pine   Pine Script v6 indicator
├── AGENTS.md                      agent instructions
├── NOTICE                         MIT attribution to upstream
├── backtest/                      deterministic scoring + replay engine
├── dashboard/                     static UI for paper backtest results
├── agent/SIGNAL_PROMPT.md         system prompt for the LLM
├── agent/signal.schema.json       structured signal output schema
├── docs/PACKET_SCHEMA.md          packet field reference
├── docs/SPECIFICATION.md          calculations and rules
├── examples/webhook_receiver.py   local webhook (stdlib only)
├── examples/signal_agent.py       LLM agent (stdlib only)
├── examples/run_backtest.py       one-command paper backtest
├── examples/fetch_sample_ohlcv.py refresh wider BTC-USD 1h fixture
├── examples/dashboard_server.py   local backtest dashboard server
├── examples/fixtures/sample_ohlcv.csv
├── examples/fixtures/sample_ohlcv.SOURCE.md
├── examples/sample_packet.json    example candle packet
├── examples/sample_signal.json    example signal
├── tests/                         consistency + backtest tests
└── LICENSE                        MIT
```

---

## Tests

```bash
python3 -m unittest discover -s tests -v
```

---

## Disclaimer

Education and research only. Not financial advice. LLM signals can be wrong. **Paper trade first.** Do not wire this to live brokerage APIs unless you knowingly extend it later. Not affiliated with OpenAI or TradingView.
