/* Candle Signal paper backtest dashboard (no live trading). */

function fmt(n, digits = 2) {
  if (n === null || n === undefined || Number.isNaN(n)) return "n/a";
  return Number(n).toFixed(digits);
}

function pct(n) {
  if (n === null || n === undefined) return "n/a";
  return `${(Number(n) * 100).toFixed(2)}%`;
}

function setStatus(text, isError = false) {
  const el = document.getElementById("status");
  el.textContent = text;
  el.style.color = isError ? "var(--loss)" : "var(--muted)";
}

function renderMetrics(m) {
  const cards = [
    { label: "Trades", value: String(m.trades ?? 0) },
    { label: "Win rate", value: pct(m.win_rate) },
    { label: "Avg R", value: fmt(m.avg_r), tone: (m.avg_r || 0) >= 0 ? "pos" : "neg" },
    { label: "Total R", value: fmt(m.total_r), tone: (m.total_r || 0) >= 0 ? "pos" : "neg" },
    { label: "Profit factor", value: m.profit_factor == null ? "n/a" : fmt(m.profit_factor) },
    { label: "Max DD", value: `${fmt(m.max_drawdown_r)} R`, tone: "neg" },
  ];
  const root = document.getElementById("metrics");
  root.innerHTML = cards
    .map(
      (c) => `<article class="metric">
        <p class="label">${c.label}</p>
        <p class="value ${c.tone || ""}">${c.value}</p>
      </article>`
    )
    .join("");
}

function renderEquity(equity) {
  const wrap = document.getElementById("equity-chart");
  if (!equity || equity.length < 2) {
    wrap.innerHTML = `<p class="empty">No equity points yet. Run a backtest.</p>`;
    return;
  }
  const w = 1000;
  const h = 240;
  const pad = { t: 16, r: 16, b: 28, l: 44 };
  const min = Math.min(...equity);
  const max = Math.max(...equity);
  const span = max - min || 1;
  const x = (i) => pad.l + (i / (equity.length - 1)) * (w - pad.l - pad.r);
  const y = (v) => pad.t + (1 - (v - min) / span) * (h - pad.t - pad.b);
  const pts = equity.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const zero = min <= 0 && max >= 0;
  const zeroY = y(0);
  const area = `${x(0).toFixed(1)},${y(equity[0]).toFixed(1)} ${pts} ${x(equity.length - 1).toFixed(1)},${(h - pad.b).toFixed(1)} ${x(0).toFixed(1)},${(h - pad.b).toFixed(1)}`;
  const end = equity[equity.length - 1];
  const stroke = end >= 0 ? "#0f6e56" : "#9b3b2e";
  wrap.innerHTML = `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="Equity curve in R">
    <defs>
      <linearGradient id="fill" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="${stroke}" stop-opacity="0.22"/>
        <stop offset="100%" stop-color="${stroke}" stop-opacity="0"/>
      </linearGradient>
    </defs>
    <polygon points="${area}" fill="url(#fill)"></polygon>
    ${zero ? `<line x1="${pad.l}" x2="${w - pad.r}" y1="${zeroY}" y2="${zeroY}" stroke="#c5d0d8" stroke-dasharray="4 4"/>` : ""}
    <polyline fill="none" stroke="${stroke}" stroke-width="2.5" points="${pts}">
      <animate attributeName="stroke-dasharray" from="0,2000" to="2000,0" dur="0.9s" fill="freeze"/>
    </polyline>
    <text x="${pad.l}" y="14" fill="#5a6b76" font-size="12" font-family="IBM Plex Mono, monospace">${fmt(max)}R</text>
    <text x="${pad.l}" y="${h - 8}" fill="#5a6b76" font-size="12" font-family="IBM Plex Mono, monospace">${fmt(min)}R</text>
    <text x="${w - pad.r}" y="14" text-anchor="end" fill="#14212b" font-size="13" font-family="IBM Plex Mono, monospace">end ${fmt(end)}R</text>
  </svg>`;
}

function renderTrades(trades) {
  const tbody = document.querySelector("#trades-table tbody");
  const sub = document.getElementById("trade-sub");
  if (!trades || !trades.length) {
    tbody.innerHTML = "";
    sub.textContent = "No trades";
    return;
  }
  sub.textContent = `${trades.length} closed trades`;
  tbody.innerHTML = trades
    .map((t, i) => {
      const r = t.r_multiple;
      const rClass = r > 0 ? "r-pos" : r < 0 ? "r-neg" : "";
      const sideClass = t.side === "LONG" ? "side-long" : "side-short";
      return `<tr>
        <td>${i + 1}</td>
        <td><span class="${sideClass}">${t.side}</span></td>
        <td>${fmt(t.entry)}</td>
        <td>${fmt(t.exit)}</td>
        <td class="${rClass}">${fmt(r)}</td>
        <td>${t.status}</td>
        <td>${t.entry_time || "—"}</td>
        <td>${t.exit_time || "—"}</td>
      </tr>`;
    })
    .join("");
}

function renderResult(data) {
  if (!data || !data.metrics) {
    setStatus("No saved result yet. Click Run backtest.");
    document.getElementById("metrics").innerHTML = "";
    renderEquity([]);
    renderTrades([]);
    return;
  }
  const cfg = data.config || {};
  setStatus(
    `Showing ${cfg.symbol || "backtest"} · ${data.bars || "?"} bars · threshold ${cfg.score_threshold ?? "?"} · paper only`
  );
  renderMetrics(data.metrics);
  renderEquity(data.equity || []);
  renderTrades(data.trades || []);
}

async function loadLast() {
  try {
    const res = await fetch("/api/last");
    const data = await res.json();
    if (!data.ok) {
      setStatus(data.message || "No last result.");
      return;
    }
    renderResult(data.result);
  } catch (err) {
    setStatus(`Failed to load: ${err}`, true);
  }
}

async function runBacktest(form) {
  const btn = document.getElementById("run-btn");
  btn.disabled = true;
  setStatus("Running paper backtest…");
  const body = {
    csv: form.csv.value,
    threshold: Number(form.threshold.value),
    fee_bps: Number(form.fee_bps.value),
  };
  try {
    const res = await fetch("/api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!data.ok) {
      setStatus(data.message || "Backtest failed", true);
      return;
    }
    renderResult(data.result);
  } catch (err) {
    setStatus(`Run failed: ${err}`, true);
  } finally {
    btn.disabled = false;
  }
}

document.getElementById("run-form").addEventListener("submit", (e) => {
  e.preventDefault();
  runBacktest(e.target);
});

(async function boot() {
  try {
    const res = await fetch("/api/last");
    const data = await res.json();
    if (data.ok) {
      renderResult(data.result);
      return;
    }
  } catch (_) {
    /* fall through to first run */
  }
  document.getElementById("run-form").requestSubmit();
})();
