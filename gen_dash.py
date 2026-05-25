from pathlib import Path

html = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Matadar | Trading Bot</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
<style>
*{margin:0;padding:0;box-sizing:border-box}
:root{--bg:#080c14;--card:#0d1421;--border:#1a2540;--green:#00e676;--red:#ff1744;--blue:#448aff;--yellow:#ffd740;--text:#e8f0fe;--muted:#546e8a}
body{background:var(--bg);color:var(--text);font-family:"Inter",system-ui,sans-serif;font-size:14px;min-height:100vh}
.hdr{background:linear-gradient(90deg,#0d1421,#111d35);border-bottom:1px solid var(--border);padding:0 24px;display:flex;align-items:center;justify-content:space-between;height:60px;position:sticky;top:0;z-index:100}
.logo{font-size:20px;font-weight:700;background:linear-gradient(135deg,var(--green),var(--blue));-webkit-background-clip:text;-webkit-text-fill-color:transparent}
.bot-status{display:flex;align-items:center;gap:12px}
.dot{width:8px;height:8px;border-radius:50%;background:var(--muted);transition:.3s}
.dot.on{background:var(--green);box-shadow:0 0 8px var(--green)}
#toggleBtn{background:var(--green);color:#000;border:none;padding:7px 18px;border-radius:8px;font-weight:700;cursor:pointer;font-size:13px;transition:.2s}
#toggleBtn.stop{background:var(--red);color:#fff}
.tabs{display:flex;gap:4px;padding:16px 24px 0;background:var(--card);border-bottom:1px solid var(--border)}
.tab{padding:10px 20px;cursor:pointer;color:var(--muted);border-bottom:3px solid transparent;font-weight:600;transition:.2s}
.tab.active{color:var(--green);border-color:var(--green)}
.page{display:none;padding:24px}
.page.active{display:block}
.stats-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;margin-bottom:20px}
.stat{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:16px;position:relative;overflow:hidden}
.stat::before{content:"";position:absolute;top:0;left:0;right:0;height:2px;background:linear-gradient(90deg,var(--green),var(--blue))}
.stat-label{color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.5px;margin-bottom:6px}
.stat-val{font-size:22px;font-weight:700}
.stat-val.pos{color:var(--green)}
.stat-val.neg{color:var(--red)}
.card{background:var(--card);border:1px solid var(--border);border-radius:12px;overflow:hidden;margin-bottom:20px}
.card-hdr{padding:14px 18px;border-bottom:1px solid var(--border);display:flex;align-items:center;justify-content:space-between}
.card-hdr h3{font-size:14px;font-weight:600}
.tbl-wrap{overflow-x:auto}
table{width:100%;border-collapse:collapse}
th{padding:10px 14px;text-align:left;color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.5px;border-bottom:1px solid var(--border)}
td{padding:11px 14px;border-bottom:1px solid #0f1c30;font-size:13px}
tr:last-child td{border-bottom:none}
tr:hover td{background:#0f1c2e}
.badge{padding:3px 8px;border-radius:20px;font-size:11px;font-weight:600}
.badge.pos{background:rgba(0,230,118,.15);color:var(--green)}
.badge.neg{background:rgba(255,23,68,.15);color:var(--red)}
.badge.trail{background:rgba(68,138,255,.15);color:var(--blue)}
.sell-btn{background:var(--red);color:#fff;border:none;padding:5px 12px;border-radius:6px;cursor:pointer;font-size:12px;font-weight:600}
.sell-all-btn{background:linear-gradient(135deg,#c62828,#e53935);color:#fff;border:none;padding:10px 24px;border-radius:8px;font-weight:700;font-size:14px;cursor:pointer}
.capital-row{display:flex;gap:10px;align-items:center;flex-wrap:wrap;padding:14px 18px;background:var(--card);border:1px solid var(--border);border-radius:12px;margin-bottom:20px}
.capital-row label{color:var(--muted);font-size:12px}
.capital-row input{background:#0a1525;border:1px solid var(--border);color:var(--text);padding:7px 12px;border-radius:8px;width:120px;font-size:13px}
.capital-row button{background:var(--blue);color:#fff;border:none;padding:8px 16px;border-radius:8px;cursor:pointer;font-weight:600;font-size:13px}
.chart-sel{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:16px}
.chart-sel select{background:#0a1525;border:1px solid var(--border);color:var(--text);padding:8px 12px;border-radius:8px;font-size:13px;cursor:pointer;min-width:200px}
.chart-box{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:18px;height:380px}
.chart-box canvas{max-height:340px}
.settings-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px}
.setting-card{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:20px}
.setting-card label{display:block;color:var(--muted);font-size:12px;margin-bottom:6px;text-transform:uppercase;letter-spacing:.5px}
.setting-card input{width:100%;background:#0a1525;border:1px solid var(--border);color:var(--text);padding:9px 12px;border-radius:8px;font-size:14px;margin-bottom:12px}
.setting-card .apply{background:var(--blue);color:#fff;border:none;padding:9px 18px;border-radius:8px;cursor:pointer;font-weight:600;width:100%}
.empty{text-align:center;color:var(--muted);padding:40px;font-size:13px}
.ppos{color:#00e676;font-weight:700}
.pneg{color:#ff1744;font-weight:700}
.scan-info{color:var(--muted);font-size:12px}
.hist-filter{display:flex;gap:10px;align-items:center;padding:12px 18px;border-bottom:1px solid var(--border);flex-wrap:wrap}
.hist-filter select{background:#0a1525;border:1px solid var(--border);color:var(--text);padding:6px 10px;border-radius:6px;font-size:12px}
.chart-period{display:flex;gap:6px}
.chart-period button{background:var(--card);border:1px solid var(--border);color:var(--muted);padding:5px 12px;border-radius:6px;cursor:pointer;font-size:12px}
.chart-period button.active{background:var(--green);color:#000;border-color:var(--green);font-weight:700}
th.sortable{cursor:pointer;user-select:none;transition:.2s}
th.sortable:hover{color:var(--text);background:rgba(255,255,255,0.05)}
th.sortable::after{content:' \21D5';font-size:10px;opacity:0.3;margin-left:4px}
th.sortable.asc::after{content:' \2191';opacity:1;color:var(--green)}
th.sortable.desc::after{content:' \2193';opacity:1;color:var(--green)}
</style>
</head>
<body>

<div class="hdr">
  <div class="logo">&#9889; MATADAR</div>
  <div class="bot-status">
    <span class="scan-info" id="scanInfo">Initializing...</span>
    <span class="dot" id="statusDot"></span>
    <button id="toggleBtn" onclick="toggleBot()">START BOT</button>
  </div>
</div>

<div class="tabs">
  <div class="tab active" onclick="showTab('portfolio')">&#128200; Portfolio</div>
  <div class="tab" onclick="showTab('history')">&#128203; History</div>
  <div class="tab" onclick="showTab('charts')">&#128201; Charts</div>
  <div class="tab" onclick="showTab('settings')">&#9881; Settings</div>
</div>

<!-- PORTFOLIO -->
<div class="page active" id="tab-portfolio">
  <div class="stats-grid">
    <div class="stat"><div class="stat-label">Wallet Balance</div><div class="stat-val" id="s-balance">--</div></div>
    <div class="stat"><div class="stat-label">Capital Limit</div><div class="stat-val" id="s-limit">--</div></div>
    <div class="stat"><div class="stat-label">Deployed Capital</div><div class="stat-val" id="s-deployed">--</div></div>
    <div class="stat"><div class="stat-label">Available Budget</div><div class="stat-val" id="s-avail">--</div></div>
    <div class="stat"><div class="stat-label">Realized P&amp;L</div><div class="stat-val" id="s-rpnl">--</div></div>
    <div class="stat"><div class="stat-label">Unrealized P&amp;L</div><div class="stat-val" id="s-upnl">--</div></div>
    <div class="stat"><div class="stat-label">Open Positions</div><div class="stat-val" id="s-open">--</div></div>
    <div class="stat"><div class="stat-label">Completed Trades</div><div class="stat-val" id="s-done">--</div></div>
  </div>

  <div class="capital-row">
    <span style="font-weight:700;font-size:13px;color:var(--text)">&#128176; Capital Controls</span>
    <label>Limit ($)</label>
    <input type="number" id="limitInput" placeholder="2000">
    <label>Per Trade ($)</label>
    <input type="number" id="tradeInput" placeholder="100">
    <label>Max Positions</label>
    <input type="number" id="maxInput" placeholder="20">
    <button onclick="applySettings()">Apply</button>
    <button class="sell-all-btn" onclick="sellAll()">&#128308; SELL ALL</button>
  </div>

  <div class="card">
    <div class="card-hdr">
      <h3>Active Positions (<span id="posCount">0</span>)</h3>
    </div>
    <div class="tbl-wrap">
      <table>
        <thead>
          <tr>
            <th onclick="sortPos('symbol')" class="sortable">Symbol</th>
            <th onclick="sortPos('current_price')" class="sortable">Current Price</th>
            <th onclick="sortPos('buy_price')" class="sortable">Buy Price</th>
            <th onclick="sortPos('qty')" class="sortable">Qty</th>
            <th onclick="sortPos('current_value')" class="sortable">Value</th>
            <th onclick="sortPos('pnl_pct')" class="sortable desc">P&amp;L %</th>
            <th onclick="sortPos('pnl_usd')" class="sortable">P&amp;L $</th>
            <th onclick="sortPos('peak_roi')" class="sortable">Peak ROI</th>
            <th onclick="sortPos('trailing_active')" class="sortable">Trailing</th>
            <th>Action</th>
          </tr>
        </thead>
        <tbody id="posBody"><tr><td colspan="10" class="empty">Waiting for data...</td></tr></tbody>
      </table>
    </div>
  </div>
</div>

<!-- HISTORY -->
<div class="page" id="tab-history">
  <div class="card">
    <div class="card-hdr"><h3>Trade History (<span id="histCount">0</span>)</h3></div>
    <div class="hist-filter">
      <label style="color:var(--muted);font-size:12px">Filter:</label>
      <select id="histFilter" onchange="renderHistory()">
        <option value="all">All Trades</option>
        <option value="profit">Profitable Only</option>
        <option value="loss">Losses Only</option>
      </select>
    </div>
    <div class="tbl-wrap">
      <table>
        <thead>
          <tr>
            <th onclick="sortHist('symbol')" class="sortable">Symbol</th>
            <th onclick="sortHist('buy_price')" class="sortable">Buy Price</th>
            <th onclick="sortHist('sell_price')" class="sortable">Sell Price</th>
            <th onclick="sortHist('qty')" class="sortable">Qty</th>
            <th onclick="sortHist('pnl_pct')" class="sortable">P&amp;L %</th>
            <th onclick="sortHist('pnl_usd')" class="sortable">P&amp;L $</th>
            <th onclick="sortHist('peak_roi')" class="sortable">Peak ROI</th>
            <th onclick="sortHist('exit_reason')" class="sortable">Exit</th>
            <th onclick="sortHist('buy_time')" class="sortable">Buy Time</th>
            <th onclick="sortHist('sell_time')" class="sortable desc">Sell Time</th>
          </tr>
        </thead>
        <tbody id="histBody"><tr><td colspan="10" class="empty">No trades yet.</td></tr></tbody>
      </table>
    </div>
  </div>
</div>

<!-- CHARTS -->
<div class="page" id="tab-charts">
  <div class="chart-sel">
    <label style="color:var(--muted);font-size:13px">Chart:</label>
    <select id="chartSymbol" onchange="loadChart()">
      <option value="global">Global Portfolio Value</option>
    </select>
    <div class="chart-period">
      <button class="active" onclick="setChartLimit(200,this)">All</button>
      <button onclick="setChartLimit(60,this)">1H</button>
      <button onclick="setChartLimit(30,this)">30m</button>
    </div>
  </div>
  <div class="chart-box">
    <canvas id="mainChart"></canvas>
  </div>
</div>

<!-- SETTINGS -->
<div class="page" id="tab-settings">
  <div class="settings-grid">
    <div class="setting-card">
      <h3 style="margin-bottom:16px;font-size:15px">&#128176; Capital Management</h3>
      <label>Capital Limit ($)</label>
      <input type="number" id="cfg-limit" placeholder="2000">
      <label>Per Trade Amount ($)</label>
      <input type="number" id="cfg-trade" placeholder="100">
      <label>Max Concurrent Positions</label>
      <input type="number" id="cfg-max" placeholder="20">
      <button class="apply" onclick="saveSettings()">Save Settings</button>
    </div>
    <div class="setting-card">
      <h3 style="margin-bottom:16px;font-size:15px">&#128202; Strategy (Read-Only)</h3>
      <label>Min Price</label><input value="$0.001" readonly style="opacity:.5">
      <label>Max Price</label><input value="$1.00" readonly style="opacity:.5">
      <label>Buy Threshold (7d High dip)</label><input value="-5%" readonly style="opacity:.5">
      <label>Trailing Start</label><input value="+1.5%" readonly style="opacity:.5">
      <label>Trailing Gap</label><input value="-0.2% from peak" readonly style="opacity:.5">
      <label>Min Profit Floor</label><input value="+1.3%" readonly style="opacity:.5">
      <label>Hard Take-Profit</label><input value="+8%" readonly style="opacity:.5">
    </div>
    <div class="setting-card">
      <h3 style="margin-bottom:16px;font-size:15px">&#128680; Error Log</h3>
      <div id="errLog" style="font-size:11px;color:var(--red);max-height:240px;overflow-y:auto;font-family:monospace;line-height:1.6">No errors.</div>
    </div>
  </div>
</div>

<script>
let botRunning = false;
let allHistory = [];
let mainChart = null;
let chartLimit = 200;
let currentPositions = [];
let sortCol = 'pnl_pct';
let sortDesc = true;
let histSortCol = 'sell_time';
let histSortDesc = true;

const TABS = ['portfolio','history','charts','settings'];

function showTab(name) {
  document.querySelectorAll('.tab').forEach((t,i) => t.classList.toggle('active', TABS[i] === name));
  document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
  document.getElementById('tab-' + name).classList.add('active');
  if (name === 'charts') loadChart();
}

function cls(v) { return parseFloat(v) >= 0 ? 'ppos' : 'pneg'; }
function sign(v) { return parseFloat(v) >= 0 ? '+' : ''; }
function fmtP(v) { return sign(v) + parseFloat(v).toFixed(2) + '%'; }
function fmtD(v) { const n=parseFloat(v); return (n>=0?'+':'-') + '$' + Math.abs(n).toFixed(2); }
function fmtPrice(v) { return '$' + parseFloat(v).toFixed(6); }

async function fetchStatus() {
  try {
    const d = await (await fetch('/api/status')).json();
    botRunning = d.running;
    document.getElementById('statusDot').className = 'dot' + (d.running ? ' on' : '');
    const btn = document.getElementById('toggleBtn');
    btn.textContent = d.running ? 'STOP BOT' : 'START BOT';
    btn.className = d.running ? 'stop' : '';
    document.getElementById('scanInfo').textContent = 'Scan #' + d.scan_count + ' @ ' + d.last_scan;
    document.getElementById('s-balance').textContent = '$' + parseFloat(d.wallet_balance).toFixed(2);
    document.getElementById('s-limit').textContent = '$' + parseFloat(d.capital_limit).toFixed(0);
    document.getElementById('s-deployed').textContent = '$' + parseFloat(d.deployed_capital).toFixed(2);
    document.getElementById('s-avail').textContent = '$' + parseFloat(d.available_budget).toFixed(2);
    const rp = document.getElementById('s-rpnl');
    rp.textContent = fmtD(d.realized_pnl_usd); rp.className = 'stat-val ' + (d.realized_pnl_usd >= 0 ? 'pos' : 'neg');
    const up = document.getElementById('s-upnl');
    up.textContent = fmtD(d.unrealized_pnl); up.className = 'stat-val ' + (d.unrealized_pnl >= 0 ? 'pos' : 'neg');
    document.getElementById('s-open').textContent = d.open_positions;
    document.getElementById('s-done').textContent = d.completed_trades;
    const errs = d.errors || [];
    document.getElementById('errLog').innerHTML = errs.length ? errs.map(e => '<div>' + e + '</div>').join('') : 'No errors.';
    ['limitInput','cfg-limit'].forEach(id => { const el=document.getElementById(id); if(!el.dataset.touched) el.value=d.capital_limit; });
    ['tradeInput','cfg-trade'].forEach(id => { const el=document.getElementById(id); if(!el.dataset.touched) el.value=d.trade_amount; });
    ['maxInput','cfg-max'].forEach(id => { const el=document.getElementById(id); if(!el.dataset.touched) el.value=d.max_trades; });
  } catch(e) { console.warn('Status fetch failed', e); }
}

function sortPos(col) {
  if (sortCol === col) {
    sortDesc = !sortDesc;
  } else {
    sortCol = col;
    sortDesc = true;
  }
  document.querySelectorAll('#tab-portfolio th.sortable').forEach(th => {
    th.classList.remove('asc', 'desc');
    if (th.getAttribute('onclick').includes(col)) {
      th.classList.add(sortDesc ? 'desc' : 'asc');
    }
  });
  renderPositions();
}

function renderPositions() {
  const data = [...currentPositions];
  document.getElementById('posCount').textContent = data.length;
  const tbody = document.getElementById('posBody');
  if (!data.length) { tbody.innerHTML = '<tr><td colspan="10" class="empty">No open positions. Bot will scan every 5s when running.</td></tr>'; return; }
  
  data.sort((a, b) => {
    let valA = a[sortCol];
    let valB = b[sortCol];
    if (typeof valA === 'string') { valA = valA.toLowerCase(); valB = valB.toLowerCase(); }
    if (valA < valB) return sortDesc ? 1 : -1;
    if (valA > valB) return sortDesc ? -1 : 1;
    return 0;
  });

  tbody.innerHTML = data.map(p => `
    <tr>
      <td><strong>${p.symbol.replace('USDT','')}</strong><br><span style="color:var(--muted);font-size:10px">${p.symbol}</span></td>
      <td>${fmtPrice(p.current_price)}</td>
      <td>${fmtPrice(p.buy_price)}</td>
      <td>${parseFloat(p.qty).toFixed(4)}</td>
      <td>$${parseFloat(p.current_value).toFixed(2)}</td>
      <td class="${cls(p.pnl_pct)}">${fmtP(p.pnl_pct)}</td>
      <td class="${cls(p.pnl_usd)}">${fmtD(p.pnl_usd)}</td>
      <td>${fmtP(p.peak_roi)}</td>
      <td>${p.trailing_active ? '<span class="badge trail">&#9654; ACTIVE</span>' : '<span style="color:var(--muted)">Waiting</span>'}</td>
      <td><button class="sell-btn" onclick="sellOne('${p.symbol}')">Sell</button></td>
    </tr>`).join('');
    
  const sel = document.getElementById('chartSymbol');
  const existing = Array.from(sel.options).map(o => o.value);
  data.forEach(p => { if (!existing.includes(p.symbol)) { const o=document.createElement('option'); o.value=p.symbol; o.textContent=p.symbol.replace('USDT','') + ' / USDT'; sel.appendChild(o); } });
}

async function fetchPositions() {
  try {
    currentPositions = await (await fetch('/api/positions')).json();
    renderPositions();
  } catch(e) { console.warn('Positions fetch failed', e); }
}

async function fetchHistory() {
  try {
    allHistory = await (await fetch('/api/history')).json();
    renderHistory();
  } catch(e) { console.warn('History fetch failed', e); }
}

function sortHist(col) {
  if (histSortCol === col) {
    histSortDesc = !histSortDesc;
  } else {
    histSortCol = col;
    histSortDesc = true;
  }
  document.querySelectorAll('#tab-history th.sortable').forEach(th => {
    th.classList.remove('asc', 'desc');
    if (th.getAttribute('onclick').includes(col)) {
      th.classList.add(histSortDesc ? 'desc' : 'asc');
    }
  });
  renderHistory();
}

function renderHistory() {
  const filter = document.getElementById('histFilter').value;
  let data = [...allHistory];
  if (filter === 'profit') data = data.filter(h => h.pnl_pct >= 0);
  if (filter === 'loss') data = data.filter(h => h.pnl_pct < 0);
  
  data.sort((a, b) => {
    let valA = a[histSortCol];
    let valB = b[histSortCol];
    if (typeof valA === 'string') { valA = valA.toLowerCase(); valB = valB.toLowerCase(); }
    if (valA < valB) return histSortDesc ? 1 : -1;
    if (valA > valB) return histSortDesc ? -1 : 1;
    return 0;
  });

  document.getElementById('histCount').textContent = data.length;
  const tbody = document.getElementById('histBody');
  if (!data.length) { tbody.innerHTML = '<tr><td colspan="10" class="empty">No completed trades yet.</td></tr>'; return; }
  tbody.innerHTML = data.map(h => `
    <tr>
      <td><strong>${h.symbol.replace('USDT','')}</strong></td>
      <td>${fmtPrice(h.buy_price)}</td>
      <td>${fmtPrice(h.sell_price)}</td>
      <td>${parseFloat(h.qty).toFixed(4)}</td>
      <td class="${cls(h.pnl_pct)}">${fmtP(h.pnl_pct)}</td>
      <td class="${cls(h.pnl_usd)}">${fmtD(h.pnl_usd)}</td>
      <td>${fmtP(h.peak_roi)}</td>
      <td><span class="badge ${h.pnl_pct>=0?'pos':'neg'}">${h.exit_reason}</span></td>
      <td style="color:var(--muted);font-size:11px">${new Date(h.buy_time).toLocaleString()}</td>
      <td style="color:var(--muted);font-size:11px">${new Date(h.sell_time).toLocaleString()}</td>
    </tr>`).join('');
}

async function loadChart() {
  const sym = document.getElementById('chartSymbol').value;
  const canvas = document.getElementById('mainChart');
  if (mainChart) { mainChart.destroy(); mainChart = null; }
  try {
    let labels=[], values=[], label='', buyPrice=null;
    if (sym === 'global') {
      const data = await (await fetch('/api/portfolio-history')).json();
      const slice = data.slice(-chartLimit);
      labels = slice.map(d => new Date(d.time).toLocaleTimeString());
      values = slice.map(d => d.value);
      label = 'Portfolio Value (USDT)';
    } else {
      const data = await (await fetch('/api/chart/' + sym)).json();
      const slice = data.candles.slice(-chartLimit);
      labels = slice.map(c => new Date(c.time).toLocaleTimeString());
      values = slice.map(c => c.close);
      label = sym + ' Price';
      buyPrice = data.buy_price;
    }
    const datasets = [{
      label, data: values,
      borderColor: '#00e676', backgroundColor: 'rgba(0,230,118,0.08)',
      borderWidth: 2, pointRadius: 0, fill: true, tension: 0.3
    }];
    if (buyPrice) {
      datasets.push({ label: 'Buy Price', data: Array(values.length).fill(buyPrice),
        borderColor: '#ffd740', borderWidth: 1, borderDash: [6,4], pointRadius: 0, fill: false });
    }
    mainChart = new Chart(canvas, {
      type: 'line',
      data: { labels, datasets },
      options: {
        responsive: true, maintainAspectRatio: false,
        plugins: { legend: { labels: { color: '#e8f0fe' } } },
        scales: {
          x: { ticks: { color: '#546e8a', maxTicksLimit: 10 }, grid: { color: '#1a2540' } },
          y: { ticks: { color: '#546e8a' }, grid: { color: '#1a2540' } }
        }
      }
    });
  } catch(e) { console.warn('Chart load failed', e); }
}

function setChartLimit(n, btn) {
  chartLimit = n;
  document.querySelectorAll('.chart-period button').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  loadChart();
}

async function toggleBot() {
  await fetch('/api/bot/toggle', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({running: !botRunning}) });
  fetchStatus();
}

async function sellOne(symbol) {
  if (!confirm('Sell ' + symbol + ' at market price?')) return;
  const r = await fetch('/api/sell/' + symbol, { method: 'POST' });
  if (!r.ok) { alert('Sell failed: ' + await r.text()); return; }
  fetchPositions(); fetchHistory();
}

async function sellAll() {
  if (!confirm('SELL ALL open positions at market price? This cannot be undone.')) return;
  await fetch('/api/sell-all', { method: 'POST' });
  fetchPositions(); fetchHistory();
}

async function applySettings() {
  const body = {};
  const l = parseFloat(document.getElementById('limitInput').value);
  const t = parseFloat(document.getElementById('tradeInput').value);
  const m = parseInt(document.getElementById('maxInput').value);
  if (!isNaN(l) && l > 0) body.capital_limit = l;
  if (!isNaN(t) && t > 0) body.trade_amount = t;
  if (!isNaN(m) && m > 0) body.max_trades = m;
  await fetch('/api/settings', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body) });
  fetchStatus();
}

async function saveSettings() {
  const body = {};
  const l = parseFloat(document.getElementById('cfg-limit').value);
  const t = parseFloat(document.getElementById('cfg-trade').value);
  const m = parseInt(document.getElementById('cfg-max').value);
  if (!isNaN(l) && l > 0) body.capital_limit = l;
  if (!isNaN(t) && t > 0) body.trade_amount = t;
  if (!isNaN(m) && m > 0) body.max_trades = m;
  await fetch('/api/settings', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body) });
  alert('Settings saved!');
  fetchStatus();
}

// Mark inputs as touched to stop auto-fill overwriting
document.querySelectorAll('input[type=number]').forEach(el => el.addEventListener('input', () => el.dataset.touched = '1'));

async function refresh() {
  await fetchStatus();
  await fetchPositions();
  await fetchHistory();
}

refresh();
setInterval(refresh, 3000);
</script>
</body>
</html>"""

Path("dashboard.html").write_text(html, encoding="utf-8")
print(f"dashboard.html written: {len(html)} bytes")
