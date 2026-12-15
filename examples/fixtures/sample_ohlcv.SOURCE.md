# sample_ohlcv.csv source

- **Symbol:** BTC-USD (Yahoo Finance crypto chart)
- **Interval:** 1 hour (`interval=1h`)
- **Source:** Yahoo Finance public chart API  
  `https://query1.finance.yahoo.com/v8/finance/chart/BTC-USD`
- **Range requested:** `1y` (~12 months)
- **Fetched (UTC):** 2026-12-15T13:51:24Z
- **Bars written:** 8759
- **UTC range:** 2025-12-15T13:00:00Z → 2026-12-15T12:00:00Z
- **Assumptions:** Spot-style Yahoo BTC-USD hourly OHLC; volume as provided by Yahoo; incomplete/forming last hour dropped; no fees/slippage in the CSV. For paper backtests only — not a brokerage feed.

Regenerate from repo root:

```bash
python3 examples/fetch_sample_ohlcv.py
```
