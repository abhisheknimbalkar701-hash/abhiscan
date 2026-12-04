// INDRA NSE - scanner + paper trading dashboard (broker la order jat nahi)
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const fmt = (x, d = 2) => (x == null || isNaN(x)) ? "—" : Number(x).toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });
const pct = (x) => (x == null) ? "—" : `${x > 0 ? "+" : ""}${Number(x).toFixed(2)}%`;
const sgn = (x, d = 0) => (x == null) ? "—" : `${x > 0 ? "+" : x < 0 ? "−" : ""}${fmt(Math.abs(x), d)}`;
const cls = (x) => x > 0 ? "up" : x < 0 ? "down" : "dim";
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const ALL = ["ORB", "PDH", "VWAP", "FLAG"];
const store = {
  get(k, d) { try { const v = localStorage.getItem("indra." + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("indra." + k, JSON.stringify(v)); } catch { } },
};
const F = { side: store.get("side", 0), score: store.get("score", 60), pass: store.get("pass", false), fresh: store.get("fresh", false),
  conf: store.get("conf", false), paper: store.get("paper", false), notify: store.get("notify", false) };
let S = null, selId = null, firstLoad = true, seenAlerts = new Set(), labMode = store.get("labMode", "backtest"), LAB = null;
const tip = $("#tip");
function showTip(e, html) { tip.innerHTML = html; tip.style.display = "block";
  const x = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 10); tip.style.left = x + "px"; tip.style.top = (e.clientY + 14) + "px"; }
function hideTip() { tip.style.display = "none"; }

// =============== filters / tabs ===============
function initUI() {
  $$("#f-side button").forEach(b => { b.classList.toggle("on", +b.dataset.v === F.side);
    b.onclick = () => { F.side = +b.dataset.v; store.set("side", F.side); $$("#f-side button").forEach(x => x.classList.toggle("on", x === b)); renderFeed(); }; });
  $$(".tg").forEach(b => { b.classList.toggle("on", F[b.dataset.k]);
    b.onclick = () => { F[b.dataset.k] = !F[b.dataset.k]; store.set(b.dataset.k, F[b.dataset.k]); b.classList.toggle("on"); renderFeed(); }; });
  const sc = $("#f-score"); sc.value = F.score; $("#f-score-v").textContent = F.score;
  sc.oninput = () => { F.score = +sc.value; $("#f-score-v").textContent = F.score; store.set("score", F.score); renderFeed(); };
  $("#f-notify").checked = F.notify;
  $("#f-notify").onchange = e => { F.notify = e.target.checked; store.set("notify", F.notify); if (F.notify && "Notification" in window) Notification.requestPermission(); };
  $$(".tab").forEach(t => t.onclick = () => {
    $$(".tab").forEach(x => x.classList.toggle("active", x === t));
    $$(".view").forEach(v => v.classList.toggle("active", v.id === "view-" + t.dataset.tab));
    store.set("tab", t.dataset.tab);
    if (t.dataset.tab === "lab") loadLab();
  });
  const savedTab = store.get("tab", "cc"); const tb = $(`.tab[data-tab="${savedTab}"]`); if (tb && savedTab !== "cc") tb.click();
  $("#rescan").onclick = async () => { $("#rescan").disabled = true; await fetch("/api/scan", { method: "POST" });
    setTimeout(() => { load(); $("#rescan").disabled = false; }, 6000); };
  $$("#lab-mode button").forEach(b => { b.classList.toggle("on", b.dataset.v === labMode);
    b.onclick = () => { labMode = b.dataset.v; store.set("labMode", labMode); $$("#lab-mode button").forEach(x => x.classList.toggle("on", x === b)); loadLab(); }; });
  $("#lab-rerun").onclick = async () => { if (!confirmRerun()) return; await fetch("/api/backfill?force=1", { method: "POST" }); load(); };
  $("#lab-search").oninput = () => renderLabTable();
}
function confirmRerun() { $("#lab-rerun").textContent = "⟳ Chalu zala…"; setTimeout(() => $("#lab-rerun").textContent = "⟳ Backtest punha chalva", 4000); return true; }

function filtered() {
  if (!S) return [];
  return S.calls.filter(c => (!F.side || c.side === F.side) && c.score >= F.score && (!F.fresh || c.fresh) && (!F.conf || c.n >= 2)
    && (!F.pass || c.guard.every(g => g.ok)) && (!F.paper || (c.paper && c.paper.status === "TAKEN")));
}

// =============== header ===============
function spark(arr, up) {
  if (!arr || arr.length < 2) return "";
  const w = 56, h = 20, mn = Math.min(...arr), mx = Math.max(...arr), r = (mx - mn) || 1;
  const pts = arr.map((v, i) => `${(i / (arr.length - 1) * w).toFixed(1)},${(h - (v - mn) / r * h).toFixed(1)}`).join(" ");
  const col = up ? "var(--up)" : "var(--down)";
  return `<svg width="${w}" height="${h}"><polyline points="${pts}" fill="none" stroke="${col}" stroke-width="1.5" style="filter:drop-shadow(0 0 3px ${col})"/></svg>`;
}
function renderHeader() {
  const h = S.header || {};
  $("#tickers").innerHTML = ["NIFTY", "BANKNIFTY", "VIX"].filter(k => h[k]).map(k => `
    <div class="tick"><span class="n">${k === "VIX" ? "INDIA VIX" : k}</span><span class="v">${fmt(h[k].last)}</span>
      <span class="c ${cls(k === "VIX" ? -h[k].chg : h[k].chg)}">${pct(h[k].chg)}</span>${spark(h[k].series, k === "VIX" ? h[k].chg <= 0 : h[k].chg >= 0)}</div>`).join("");
  const tot = (h.adv || 0) + (h.dec || 0);
  $("#pulse").innerHTML = tot ? `<div class="bar"><span style="width:${h.adv / tot * 100}%"></span></div>
    <div class="lbl"><span class="up">▲ ${h.adv}</span><span>breadth</span><span class="down">${h.dec} ▼</span></div>` : "";
  const m = $("#market"), demo = (h.source || "").startsWith("DEMO");
  m.textContent = demo ? "DEMO DATA" : (h.market || "…");
  m.className = "badge " + (demo ? "demo" : (h.market || "").startsWith("LIVE") ? "live" : "");
  $("#datatime").innerHTML = h.data_time ? `Data <b>${h.data_time}</b> · ${h.session}` : "Data —";
  $("#scaninfo").textContent = S.status === "error" ? `⚠ ${S.error}` : `Scan #${S.scan_no} @ ${S.scanned_at || "—"} · ${h.universe || ""}`;
  const bf = S.backfill || {};
  $("#bfchip").textContent = bf.status === "running" ? `◴ Backtest ${bf.done}/${bf.total}` : bf.status === "download" ? "◴ 60-divas data…" : "";
}

// =============== feed ===============
function ring(score, size = 38) {
  const r = size / 2 - 3, c = 2 * Math.PI * r, col = score >= 85 ? "var(--up)" : score >= 75 ? "var(--cyan)" : score >= 65 ? "var(--amber)" : "var(--faint)";
  return `<div class="ring" style="width:${size}px;height:${size}px"><svg width="${size}" height="${size}"><circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke="rgba(110,160,255,.15)" stroke-width="3"/>
    <circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke="${col}" stroke-width="3" stroke-linecap="round" stroke-dasharray="${c * score / 100} ${c}" style="filter:drop-shadow(0 0 4px ${col})"/></svg><b>${score}</b></div>`;
}
function dots(n) { return `<span class="dots">${[0, 1, 2, 3].map(i => `<i class="${i < n ? "on" : ""}"></i>`).join("")}</span>`; }
const stLabel = s => s === "OPEN" ? "CHALU" : s === "EOD" ? "DIVAS SAMPLA" : s;
function paperBadge(p) {
  if (!p || !p.status) return "";
  if (p.status === "TAKEN" && p.trade) return `<span class="pb TAKEN" title="Paper trade">PAPER ${p.trade.status === "OPEN" ? "CHALU" : sgn(p.trade.net_pnl) + "₹"}</span>`;
  return `<span class="pb ${p.status}" title="${esc(p.reason || "")}">${p.status === "SKIP" ? "SKIP" : p.status}</span>`;
}
function renderFeed() {
  const rows = filtered();
  $("#count").textContent = rows.length;
  $("#feedmeta").textContent = S ? `/ ${S.calls.length} · ${S.calls.filter(c => c.n >= 2).length} confluence` : "";
  if (!rows.length) { $("#cards").innerHTML = `<div class="empty">${S ? "Hya filters madhe call nahi" : "Scan chalu ahe…"}</div>`; return; }
  $("#cards").innerHTML = rows.slice(0, 150).map(c => {
    const have = c.setups.map(s => s.setup);
    return `<div class="card ${c.side > 0 ? "b" : "s"} ${c.id === selId ? "sel" : ""}" data-id="${esc(c.id)}">
      <div class="r1"><div><div class="sym">${esc(c.symbol)} ${c.fresh ? '<span class="fresh">FRESH</span>' : ""}</div><div class="sec">${esc(c.sector)} · ${c.time}${c.asof_time !== c.time ? "→" + c.asof_time : ""}</div></div>
        <span class="pill ${c.side > 0 ? "b" : "s"}">${c.side > 0 ? "BUY" : "SELL"}</span>${ring(c.score)}</div>
      <div class="r2"><div class="chips">${ALL.map(s => `<span class="sc ${have.includes(s) ? "on" : ""}">${s}</span>`).join("")}</div>${dots(c.n)}</div>
      <div class="r3"><span>${fmt(c.plan.entry)} → <span class="up">${fmt(c.plan.t1)}</span> / <span class="down">${fmt(c.plan.sl)}</span></span>
        <span>${c.conflict ? '<span class="warn-ic" title="Conflict">⚠</span> ' : ""}${paperBadge(c.paper)} <span class="st ${c.status}">${stLabel(c.status)}</span></span></div></div>`;
  }).join("");
  $("#cards").onclick = e => { const el = e.target.closest(".card"); if (el) select(el.dataset.id); };
}
function select(id) {
  selId = id;
  $$(".card").forEach(x => x.classList.toggle("sel", x.dataset.id === id));
  const c = S.calls.find(x => x.id === id); if (!c) return;
  renderStage(c); renderSide(c);
}

// =============== stage (center) ===============
let chartCache = {};
function renderStage(c) {
  const p = c.plan, side = c.side > 0;
  const parts = [["Trend", c.parts.trend, 25], ["Volume", c.parts.volume, 20], ["RS vs Nifty", c.parts.rs, 20], ["Setup quality", c.parts.setup, 20], ["Room (RR)", c.parts.room, 15]];
  const bonus = [];
  if (c.n > 1) bonus.push(`+${(c.n - 1) * 5} confluence`);
  if (c.sector_ok) bonus.push("+3 sector");
  if (c.conflict) bonus.push("−15 conflict");
  $("#stage").innerHTML = `
    <div class="s-head"><div><h1>${esc(c.symbol)} <span class="pill ${side ? "b" : "s"}" style="font-size:12px">${side ? "BUY ▲" : "SELL ▼"}</span> ${dots(c.n)}</h1>
      <div class="sub">${esc(c.sector)} · pahila trigger ${c.time} · shevatcha confirmation ${c.asof_time}${c.sector_chg != null ? ` · sector ${pct(c.sector_chg)}` : ""}</div></div>
      <div class="px">${fmt(c.last)}<small class="${cls(c.chg)}">${pct(c.chg)} aaj</small></div></div>
    <div class="timeline">${c.setups.map((s, i) => `${i ? '<span class="ln"></span>' : ""}<span class="tl"><b>${s.setup}</b> ${s.time} <span class="dim">(${s.score})</span></span>`).join("")}</div>
    <div class="chart" id="chart"><div class="empty">Chart yetoy…</div></div>
    <div class="legend"><span><i style="background:var(--amber)"></i>VWAP</span><span><i style="background:var(--cyan)"></i>Entry</span><span><i style="background:var(--down)"></i>SL zone</span>
      <span><i style="background:var(--up)"></i>T1 / T2 zone</span><span><i style="background:var(--faint)"></i>PDH/PDL · ORH/ORL</span><span>◆ setup trigger</span><span>● paper entry/exit</span></div>
    <div class="tiles">
      <div class="tile"><small>Entry</small><b class="cy">${fmt(p.entry)}</b></div><div class="tile"><small>Stop loss</small><b class="down">${fmt(p.sl)}</b></div>
      <div class="tile"><small>Target 1 · ${S.config.t1_r}R</small><b class="up">${fmt(p.t1)}</b></div><div class="tile"><small>Target 2 · ${S.config.t2_r}R</small><b class="up">${fmt(p.t2)}</b></div>
      <div class="tile"><small>Qty · ${S.config.risk_pct}% risk</small><b>${p.qty}</b></div><div class="tile"><small>Risk ₹</small><b>${fmt(p.risk_amt, 0)} <span class="dim" style="font-size:11px">${p.risk_pct}%</span></b></div>
    </div>
    <div class="s-grid"><div id="radar"></div><div>
      <div class="parts">${parts.map(([n, v, m]) => `<span>${n}</span><span class="bar"><span style="width:${v / m * 100}%"></span></span><span class="num">${fmt(v, 0)}/${m}</span>`).join("")}</div>
      <p class="meta" style="margin:10px 0 0">Sarvat changla setup ${c.best_score} ${bonus.length ? "· " + bonus.join(" · ") : ""} = <b style="color:var(--text)">${c.score}</b><br>
        RVOL ${fmt(c.rvol, 2)}x · Nifty peksha ${sgn(c.rs, 2)}% · pudhchya level paryant ${c.room_r >= 3.5 ? "3R+" : fmt(c.room_r, 1) + "R"} · aatacha nikal <span class="st ${c.status}">${stLabel(c.status)}</span> ${sgn(c.r_now, 1)}R</p>
      <div>${(c.tags || []).map(t => `<span class="tag">${esc(t)}</span>`).join("")}</div></div></div>`;
  $("#radar").innerHTML = radar(parts);
  drawChart(c);
}
function radar(parts) {
  const W = 220, cx = W / 2, cy = 105, R = 78, n = parts.length;
  const pt = (k, f) => [cx + Math.sin(2 * Math.PI * k / n) * R * f, cy - Math.cos(2 * Math.PI * k / n) * R * f];
  let g = "";
  [.25, .5, .75, 1].forEach(f => g += `<polygon points="${parts.map((_, k) => pt(k, f).join(",")).join(" ")}" fill="none" stroke="rgba(110,160,255,.13)"/>`);
  parts.forEach((p, k) => { const [x, y] = pt(k, 1), [lx, ly] = pt(k, 1.22);
    g += `<line x1="${cx}" y1="${cy}" x2="${x}" y2="${y}" stroke="rgba(110,160,255,.13)"/><text x="${lx}" y="${ly + 3}" fill="var(--dim)" font-size="9.5" text-anchor="middle">${p[0].split(" ")[0]}</text>`; });
  const poly = parts.map((p, k) => pt(k, Math.max(.04, p[1] / p[2])).join(",")).join(" ");
  g += `<polygon points="${poly}" fill="rgba(56,189,248,.18)" stroke="var(--cyan)" stroke-width="2" style="filter:drop-shadow(0 0 6px rgba(56,189,248,.6))"/>`;
  parts.forEach((p, k) => { const [x, y] = pt(k, Math.max(.04, p[1] / p[2])); g += `<circle cx="${x}" cy="${y}" r="3" fill="var(--cyan)"/>`; });
  return `<svg viewBox="0 0 ${W} 215" width="100%">${g}</svg>`;
}
async function drawChart(c) {
  let d = chartCache[c.symbol];
  if (!d) { const r = await fetch(`/api/chart/${encodeURIComponent(c.symbol)}`);
    if (!r.ok) { $("#chart").innerHTML = `<div class="empty">Chart data nahi</div>`; return; } d = chartCache[c.symbol] = await r.json(); }
  if (selId !== c.id) return;
  const el = $("#chart"), W = Math.max(320, el.clientWidth - 16), H = 330, VOLH = 46, PR = 62, PT = 16, PB = 18;
  const n = d.c.length, p = c.plan, side = c.side;
  const lv = Object.entries(d.levels).filter(([, v]) => v != null);
  let lo = Math.min(...d.l), hi = Math.max(...d.h); const span0 = hi - lo;
  [p.sl, p.t1, p.t2, ...lv.map(x => x[1])].forEach(v => { if (v > lo - span0 * .7 && v < hi + span0 * .7) { lo = Math.min(lo, v); hi = Math.max(hi, v); } });
  const pad = (hi - lo) * .04; lo -= pad; hi += pad;
  const cw = (W - PR) / n, y = v => PT + (hi - v) / (hi - lo) * (H - VOLH - PT - PB), x = i => i * cw + cw / 2;
  const vmax = Math.max(...d.v) || 1, si = d.t.indexOf(c.time);
  let g = `<defs><linearGradient id="gup" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#22d3a6" stop-opacity=".22"/><stop offset="1" stop-color="#22d3a6" stop-opacity=".04"/></linearGradient>
    <linearGradient id="gdn" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#ff4d7d" stop-opacity=".22"/><stop offset="1" stop-color="#ff4d7d" stop-opacity=".06"/></linearGradient></defs>`;
  for (let k = 0; k <= 4; k++) { const v = lo + (hi - lo) * k / 4;
    g += `<line x1="0" x2="${W - PR}" y1="${y(v)}" y2="${y(v)}" stroke="rgba(110,160,255,.08)"/><text x="${W - PR + 5}" y="${y(v) + 3}" fill="var(--faint)" font-size="10" font-family="var(--mono)">${fmt(v)}</text>`; }
  d.t.forEach((t, i) => { if (i === 0 || (t.endsWith(":15") && ["10", "11", "12", "13", "14", "15"].some(hh => t.startsWith(hh))))
    g += `<text x="${i === 0 ? 2 : x(i)}" y="${H - 4}" fill="var(--faint)" font-size="10" text-anchor="${i === 0 ? "start" : "middle"}">${t}</text>`; });
  // zones
  if (si >= 0) { const x0 = x(si) - cw / 2, x1 = W - PR;
    const rz = [y(p.entry), y(p.sl)], tz = [y(p.entry), y(p.t2)];
    g += `<rect x="${x0}" y="${Math.min(...tz)}" width="${x1 - x0}" height="${Math.abs(tz[0] - tz[1])}" fill="url(#gup)"/>
          <rect x="${x0}" y="${Math.min(...rz)}" width="${x1 - x0}" height="${Math.abs(rz[0] - rz[1])}" fill="url(#gdn)"/>`; }
  lv.forEach(([k, v]) => { if (v < lo || v > hi) return;
    g += `<line x1="0" x2="${W - PR}" y1="${y(v)}" y2="${y(v)}" stroke="var(--faint)" stroke-dasharray="2 5"/><text x="4" y="${y(v) - 3}" fill="var(--faint)" font-size="9">${k}</text>`; });
  d.v.forEach((v, i) => { const hh = v / vmax * (VOLH - 8);
    g += `<rect x="${x(i) - cw * .34}" y="${H - PB - hh}" width="${Math.max(1, cw * .68)}" height="${hh}" rx="1" fill="${d.c[i] >= d.o[i] ? "#22d3a6" : "#ff4d7d"}" opacity=".28"/>`; });
  for (let i = 0; i < n; i++) { const up = d.c[i] >= d.o[i], col = up ? "#22d3a6" : "#ff4d7d", yo = y(d.o[i]), yc = y(d.c[i]);
    g += `<line x1="${x(i)}" x2="${x(i)}" y1="${y(d.h[i])}" y2="${y(d.l[i])}" stroke="${col}" stroke-width="1"/>
      <rect x="${x(i) - cw * .32}" y="${Math.min(yo, yc)}" width="${Math.max(1, cw * .64)}" height="${Math.max(1, Math.abs(yc - yo))}" rx="1" fill="${col}"/>`; }
  g += `<polyline points="${d.vwap.map((v, i) => `${x(i)},${y(v)}`).join(" ")}" fill="none" stroke="var(--amber)" stroke-width="1.6" style="filter:drop-shadow(0 0 3px rgba(251,191,36,.6))"/>`;
  if (si >= 0) { const x0 = x(si);
    [["Entry", p.entry, "#38bdf8", ""], ["SL", p.sl, "#ff4d7d", "5 3"], ["T1", p.t1, "#22d3a6", "5 3"], ["T2", p.t2, "#22d3a6", "2 3"]].forEach(([k, v, col, dash]) => {
      if (v < lo || v > hi) return;
      g += `<line x1="${x0}" x2="${W - PR}" y1="${y(v)}" y2="${y(v)}" stroke="${col}" stroke-width="1.3" stroke-dasharray="${dash}"/>
        <rect x="${W - PR + 1}" y="${y(v) - 8}" width="${PR - 2}" height="16" rx="4" fill="${col}"/><text x="${W - PR + 5}" y="${y(v) + 4}" fill="#04111f" font-size="10" font-weight="700" font-family="var(--mono)">${k} ${fmt(v, v > 999 ? 0 : 1)}</text>`; }); }
  // setup triggers
  c.setups.forEach(s => { const i = d.t.indexOf(s.time); if (i < 0) return;
    const yy = side > 0 ? y(d.l[i]) + 12 : y(d.h[i]) - 12;
    g += `<path d="M${x(i)} ${yy - 5} l5 5 -5 5 -5 -5z" fill="var(--cyan)" style="filter:drop-shadow(0 0 4px var(--cyan))"/>
      <text x="${x(i)}" y="${side > 0 ? yy + 18 : yy - 9}" fill="var(--cyan)" font-size="9" font-weight="700" text-anchor="middle" font-family="var(--mono)">${s.setup}</text>`; });
  // paper trade
  (d.trades || []).forEach(t => { const ei = d.t.indexOf(t.entry_time);
    if (ei >= 0) g += `<circle cx="${x(ei)}" cy="${y(t.entry)}" r="5" fill="none" stroke="#fff" stroke-width="2"/>`;
    (t.legs || "").split(" | ").filter(Boolean).forEach(l => { const [tm, rs, qp] = l.split(" "); const px = +qp.split("@")[1], xi = d.t.indexOf(tm);
      if (xi >= 0) g += `<circle cx="${x(xi)}" cy="${y(px)}" r="4.5" fill="${rs.startsWith("T") ? "#22d3a6" : rs === "SL" ? "#ff4d7d" : "#8b9bbd"}" stroke="#04111f" stroke-width="1.5"/>`; }); });
  el.innerHTML = `<div class="hover" id="hov">${esc(c.symbol)} · 5 min · ~15 min late</div><svg viewBox="0 0 ${W} ${H}" height="${H}" id="csvg">${g}
    <line id="xh" x1="0" x2="0" y1="${PT}" y2="${H - PB}" stroke="var(--dim)" stroke-dasharray="2 3" visibility="hidden"/></svg>`;
  const svg = $("#csvg");
  svg.onmousemove = e => { const rc = svg.getBoundingClientRect(), i = Math.floor((e.clientX - rc.left) / rc.width * W / cw);
    if (i < 0 || i >= n) return; $("#xh").setAttribute("x1", x(i)); $("#xh").setAttribute("x2", x(i)); $("#xh").setAttribute("visibility", "visible");
    $("#hov").innerHTML = `${d.t[i]}  O ${fmt(d.o[i])}  H ${fmt(d.h[i])}  L ${fmt(d.l[i])}  C <b class="${cls(d.c[i] - d.o[i])}">${fmt(d.c[i])}</b>  VWAP ${fmt(d.vwap[i])}`; };
  svg.onmouseleave = () => { $("#xh").setAttribute("visibility", "hidden"); $("#hov").textContent = `${c.symbol} · 5 min · ~15 min late`; };
}

// =============== side (right) ===============
let mcCache = {}, tmCache = {};
function renderSide(c) {
  const pp = c.paper || {}, ok = c.guard.every(g => g.ok);
  let paperHtml = "";
  if (pp.status === "TAKEN" && pp.trade) {
    const t = (S.paper.trades || []).find(x => x.trade_id === pp.trade_id) || {};
    paperHtml = `<div class="verdict TAKEN"><b>◉ PAPER TRADE</b> · ${esc(t.setups || "")} · ${t.entry_time} la ${fmt(t.entry)} · qty ${t.qty}
      <div class="legs">${(t.legs || "chalu…").split(" | ").map(esc).join("<br>")}</div>
      <div style="margin-top:6px">Net <b class="${cls(t.net_pnl)}">₹${sgn(t.net_pnl)}</b> (${sgn(t.r_multiple, 2)}R) · kharch ₹${fmt(t.charges, 0)} <span class="st ${t.result}">${t.result}</span></div></div>`;
  } else if (pp.status) {
    paperHtml = `<div class="verdict ${pp.status}"><b>${pp.status === "BLOCK" ? "✕ BLOCK" : pp.status === "WAITING" ? "◴ WAITING" : "– SKIP"}</b> · ${esc(pp.reason || "")}</div>`;
  }
  $("#side").innerHTML = `
    <div class="glass box"><h3>Time Machine <span>10,000 simulations</span></h3><div id="mc"><div class="empty">Simulation chalu…</div></div></div>
    <div class="glass box"><h3>Juna replay <span>gelya ~60 divasat ha setup</span></h3><div id="tm"><div class="empty">Juna data tapasat ahe…</div></div></div>
    <div class="glass box"><h3>Risk Guard <span class="${ok ? "up" : "down"}">${ok ? "PASS ✓" : "BLOCK ✕"}</span></h3>
      <ul class="checks">${c.guard.map(g => `<li class="${g.ok ? "ok" : "bad"}"><i>${g.ok ? "✓" : "✕"}</i>${esc(g.t)}</li>`).join("")}
        <li class="${c.score >= S.config.paper_min ? "ok" : "bad"}"><i>${c.score >= S.config.paper_min ? "✓" : "✕"}</i>Score ${c.score} (paper sathi min ${S.config.paper_min})</li></ul>
      ${paperHtml}</div>`;
  loadMC(c); loadTM(c);
}
async function loadMC(c) {
  let m = mcCache[c.id];
  if (!m) { try { m = await (await fetch(`/api/mc?id=${encodeURIComponent(c.id)}`)).json(); } catch (e) { m = { error: String(e) }; } if (!m.error) mcCache[c.id] = m; }
  if (selId !== c.id) return;
  const box = $("#mc");
  if (m.error) { box.innerHTML = `<div class="warn">${esc(m.error)}</div><p class="meta">Backtest data aalyavar (Performance Lab madhe progress) simulation chalel.</p>`; return; }
  box.innerHTML = `<div class="mc-bar"><div style="width:${m.t1_pct}%;background:var(--up)">${m.t1_pct >= 12 ? m.t1_pct + "%" : ""}</div>
      <div style="width:${m.none_pct}%;background:#56668a">${m.none_pct >= 12 ? m.none_pct + "%" : ""}</div>
      <div style="width:${m.sl_pct}%;background:var(--down)">${m.sl_pct >= 12 ? m.sl_pct + "%" : ""}</div></div>
    <div class="mc-leg"><div><b class="up">${m.t1_pct}%</b><small>T1 aadhi</small></div><div><b class="dim">${m.none_pct}%</b><small>donhi nahi</small></div><div><b class="down">${m.sl_pct}%</b><small>SL aadhi</small></div></div>
    <div class="mc-exp">Sarasari apekshit: <b class="${cls(m.exp_r)}">${sgn(m.exp_r, 2)}R</b> · ${m.days} divasanchya ${m.bars} candles varun · ${m.n.toLocaleString("en-IN")} vela.<br>
    <span class="dim">Ha andaj ahe, bhavishya nahi. News/results cha parinam yat nahi.</span></div>`;
}
async function loadTM(c) {
  const s0 = c.setups[0].setup, key = `${c.symbol}/${s0}/${c.side}`;
  let t = tmCache[key];
  if (!t) { try { const r = await fetch(`/api/timemachine/${encodeURIComponent(c.symbol)}/${s0}/${c.side > 0 ? "buy" : "sell"}`); const tx = await r.text();
    try { t = JSON.parse(tx); } catch { t = { error: `Server error (${r.status})` }; } } catch (e) { t = { error: String(e) }; } if (!t.error) tmCache[key] = t; }
  if (selId !== c.id) return;
  const box = $("#tm"); if (t.error) { box.innerHTML = `<div class="warn">${esc(t.error)}</div>`; return; }
  const th = t.this; let h = `<div class="meta" style="margin-bottom:8px">${s0} ${c.side > 0 ? "BUY" : "SELL"} · ${esc(c.symbol)} · ${t.days} divas</div>`;
  if (!th.n) h += `<div class="warn">Ha setup ya stock var ekda pan ala nahi.</div>`;
  else { if (!th.enough) h += `<div class="warn">Fakta ${th.n} udaharane (20 peksha kami), vishwasarha nahi.</div>`;
    h += `<div class="kv"><div><b>${th.n}</b><small>vela</small></div><div><b class="${th.win_pct >= 50 ? "up" : "down"}">${th.win_pct}%</b><small>nafa</small></div>
      <div><b class="${cls(th.avg_r)}">${sgn(th.avg_r, 2)}</b><small>avg R</small></div><div><b class="${cls(th.total_r)}">${sgn(th.total_r, 1)}</b><small>ekun R</small></div></div>
      <div class="sq">${th.last.map(x => `<span title="${x.date} ${x.time} ${x.status}" style="background:${x.r > 0 ? "var(--up-bg)" : "var(--down-bg)"};color:${x.r > 0 ? "var(--up)" : "var(--down)"}">${sgn(Math.round(x.r * 10) / 10, 1)}</span>`).join("")}</div>`; }
  h += `<table class="mini"><tr><th>Ya stock var setups</th><th>n</th><th>Nafa%</th><th>Avg R</th></tr>${Object.entries(t.all_setups).filter(([, v]) => v.n).map(([k, v]) =>
    `<tr><td>${k}</td><td>${v.n}</td><td class="${v.win_pct >= 50 ? "up" : "down"}">${v.win_pct}</td><td class="${cls(v.avg_r)}">${sgn(v.avg_r, 2)}</td></tr>`).join("")}</table>`;
  box.innerHTML = h;
}

// =============== paper desk ===============
function kpi(label, val, sub = "", c = "", extra = "") { return `<div class="kpi"><small>${label}</small><b class="${c}">${val}</b><span>${sub}</span>${extra}</div>`; }
function renderDesk() {
  const p = S.paper || {}, s = p.summary || {}, cfg = S.config || {};
  const lossUsed = Math.max(0, -(s.realized || 0)) / (s.limit_loss || 1) * 100;
  $("#desk-kpis").innerHTML = kpi("Aajcha net P&L", `₹${sgn(s.net)}`, `realized ₹${sgn(s.realized)} · chalu ₹${sgn(s.unrealized)}`, cls(s.net))
    + kpi("Trades", `${s.n || 0} / ${cfg.max_trades}`, `${s.open || 0} chalu · ${s.closed || 0} band`)
    + kpi("Win / Loss", `${s.wins || 0} / ${s.losses || 0}`, s.closed ? `${Math.round((s.wins || 0) / s.closed * 100)}% nafa` : "—")
    + kpi("Ekun R", sgn(s.r, 2), "risk chya patit", cls(s.r))
    + kpi("Kharch", `₹${fmt(s.charges, 0)}`, "brokerage + taxes")
    + kpi("Daily loss limit", `${Math.min(100, lossUsed).toFixed(0)}%`, `₹${fmt(s.limit_loss, 0)} paryant`, lossUsed >= 100 ? "down" : "", `<div class="meter"><i style="width:${Math.min(100, lossUsed)}%"></i></div>`);
  const tr = p.trades || [];
  $("#desk-meta").textContent = `${S.header.session || ""} · capital ₹${fmt(cfg.capital, 0)} · ${cfg.risk_pct}% risk / trade`;
  $("#desk-empty").style.display = tr.length ? "none" : "block";
  $("#desk-table tbody").innerHTML = tr.map(t => `<tr>
    <td><b>${esc(t.symbol)}</b><small>${esc(t.sector)}</small></td>
    <td><span class="pill ${t.side === "BUY" ? "b" : "s"}">${t.side}</span> ${esc(t.setups)}<small>signal ${t.signal_time} · entry ${t.entry_time}</small></td>
    <td class="num">${t.score}</td><td class="num">${fmt(t.entry)}</td><td class="num down">${fmt(t.sl)}</td><td class="num up">${fmt(t.t1)} / ${fmt(t.t2)}</td>
    <td class="num">${t.qty}</td><td>${esc(t.exit_reason)}<small>${esc(t.legs || "")}</small></td><td class="num dim">${fmt(t.charges, 0)}</td>
    <td class="num ${cls(t.net_pnl)}">${sgn(t.net_pnl)}</td><td class="num ${cls(t.r_multiple)}">${sgn(t.r_multiple, 2)}</td><td><span class="st ${t.result}">${t.result === "OPEN" ? "CHALU" : t.result}</span></td></tr>`).join("");
  $("#rules").innerHTML = [
    `Call cha score <b>${cfg.paper_min}+</b> ani Risk Guard <b>PASS</b> asel tarach trade`,
    `Entry: signal candle nantarchya candle chya <b>open</b> la (kharya bajarasarkha)`,
    `Qty: capital chya <b>${cfg.risk_pct}%</b> risk ÷ (entry − SL), capital × 5 (MIS) maryadet`,
    `<b>T1 (${cfg.t1_r}R)</b> la ardhe qty bahir, urlelyacha SL entry var (breakeven), urlele <b>T2 (${cfg.t2_r}R)</b> la`,
    `Ekach candle madhe SL ani T1 donhi = <b>SL</b> dharla (surakshit bajune)`,
    `<b>${cfg.square_off}</b> la sagle chalu trades band`,
    `Divsala max <b>${cfg.max_trades}</b> trades, ekach veli max <b>${cfg.max_open}</b>, ekach stock var divsat ekach`,
    `Aajcha tota <b>${cfg.daily_loss_pct}%</b> zala ki navin trade band`,
    `Kharch: brokerage, STT, exchange, SEBI, stamp duty, GST vajaa`,
    `Data ~15 min ushirane: khare fills yapeksha vegle asu shaktat`].map(x => `<li>${x}</li>`).join("");
}

// =============== performance lab ===============
async function loadLab() {
  $("#lab-csv").href = `/api/journal.csv?mode=${labMode}`;
  try { LAB = await (await fetch(`/api/report?mode=${labMode}`)).json(); } catch { return; }
  renderLab();
}
function renderLab() {
  const r = LAB, s = r.summary || {};
  const bf = (S && S.backfill) || {};
  $("#lab-bf").textContent = bf.status === "running" ? `Backtest chalu: ${bf.done}/${bf.total} divas` : bf.status === "download" ? "60 divasancha data yetoy…" : bf.status === "error" ? `⚠ ${bf.msg}` : (bf.msg || "");
  if (!s.n) { $("#lab-kpis").innerHTML = `<div class="kpi"><small>Journal</small><b>—</b><span>${labMode === "live" ? "Live paper trades ajun nahit" : "Backtest chalu ahe, thodya velat trades distil"}</span></div>`;
    ["#eq-chart", "#dd-chart", "#daily-chart", "#lab-by", "#calls-an", "#blocked"].forEach(id => $(id).innerHTML = ""); $("#lab-table tbody").innerHTML = ""; return; }
  $("#lab-kpis").innerHTML = kpi("Net P&L", `₹${sgn(s.net)}`, `${sgn(s.ret_pct, 1)}% capital var`, cls(s.net))
    + kpi("Trades", s.n, `${s.days} divas · ${s.green_days} hirve`)
    + kpi("Win rate", `${s.win_pct}%`, `avg nafa ₹${fmt(s.avg_win, 0)} · tota ₹${fmt(Math.abs(s.avg_loss), 0)}`, s.win_pct >= 50 ? "up" : "")
    + kpi("Profit factor", s.pf ?? "—", "ekun nafa ÷ ekun tota", (s.pf || 0) >= 1 ? "up" : "down")
    + kpi("Avg R / trade", sgn(s.avg_r, 2), `ekun ${sgn(s.total_r, 1)}R`, cls(s.avg_r))
    + kpi("Max drawdown", `₹${sgn(s.max_dd)}`, `${s.max_loss_streak} lagopath tote max`, "down")
    + kpi("Kharch", `₹${fmt(s.charges, 0)}`, `avg hold ${s.avg_hold} min`);
  $("#eq-meta").textContent = `${r.curve.length} trades`;
  lineChart($("#eq-chart"), r.curve.map(p => p.eq), r.curve.map(p => `${p.d} · ${p.id.split("-").slice(3, 4)}`), { h: 210, color: "#38bdf8", area: true, zero: true });
  lineChart($("#dd-chart"), r.curve.map(p => p.dd), r.curve.map(p => p.d), { h: 80, color: "#ff4d7d", area: true, label: "Drawdown" });
  const dp = r.daily; $("#daily-meta").textContent = `${dp.filter(x => x.pnl > 0).length} hirve / ${dp.filter(x => x.pnl < 0).length} lal divas`;
  barChart($("#daily-chart"), dp.map(x => x.pnl), dp.map(x => x.d));
  const bmax = Math.max(1, ...r.blocked.map(b => b.n));
  $("#blocked").innerHTML = r.blocked.map(b => `<div class="blk"><span>${esc(b.k)}</span><span class="bar"><i style="width:${b.n / bmax * 100}%"></i></span><span class="num">${b.n}</span></div>`).join("") || `<span class="meta">—</span>`;
  const ca = r.calls;
  $("#calls-an").innerHTML = ["Confluence", "Score", "Conflict"].map(k => `<div><h4 style="margin:0 0 6px;font-size:11px;letter-spacing:1.5px;color:var(--faint)">${k.toUpperCase()}</h4>
    <table class="bdt"><tr><th>${k}</th><th>Calls</th><th>T1 %</th><th>Avg R</th><th></th></tr>${(ca[k] || []).map(x => `<tr><td>${esc(x.k)}</td><td>${x.n}</td>
      <td>${x.t1_pct}%</td><td class="${cls(x.avg_r)}">${sgn(x.avg_r, 2)}</td><td>${rbar(x.avg_r, 1.5)}</td></tr>`).join("")}</table></div>`).join("");
  $("#lab-by").innerHTML = Object.entries(r.by).map(([k, rows]) => `<div class="glass bd"><h4>${k}</h4><table class="bdt">
    <tr><th>${k}</th><th>n</th><th>Nafa%</th><th>Avg R</th><th>Net ₹</th><th></th></tr>${rows.map(x => `<tr><td>${esc(x.k)}</td><td>${x.n}</td>
      <td class="${x.win_pct >= 50 ? "up" : "down"}">${x.win_pct}</td><td class="${cls(x.avg_r)}">${sgn(x.avg_r, 2)}</td><td class="${cls(x.net)}">${sgn(x.net)}</td><td>${rbar(x.avg_r, 1.5)}</td></tr>`).join("")}</table></div>`).join("");
  renderLabTable();
}
function rbar(v, max) { const w = Math.min(1, Math.abs(v || 0) / max) * 45;
  return `<span class="rbar"><i style="${v >= 0 ? `left:50%;width:${w}px;background:var(--up)` : `right:50%;width:${w}px;background:var(--down)`}"></i></span>`; }
function renderLabTable() {
  if (!LAB) return; const q = $("#lab-search").value.trim().toUpperCase();
  const rows = LAB.trades.filter(t => !q || t.symbol.includes(q) || (t.setups || "").includes(q) || (t.date || "").includes(q));
  $("#lab-count").textContent = `${rows.length} trades`;
  $("#lab-table tbody").innerHTML = rows.slice(0, 400).map(t => `<tr>
    <td>${t.date}<small>${t.entry_time} → ${t.exit_time || "—"}</small></td><td><b>${esc(t.symbol)}</b><small>${esc(t.sector)}</small></td>
    <td><span class="pill ${t.side === "BUY" ? "b" : "s"}">${t.side}</span> ${esc(t.setups)}</td><td class="num">${t.score}</td>
    <td class="num">${fmt(t.entry)}</td><td class="num down">${fmt(t.sl)}</td><td>${esc(t.exit_reason)}<small>${esc(t.legs)}</small></td>
    <td class="num">${t.mc_t1 == null ? "—" : t.mc_t1 + "%"}</td><td class="num ${cls(t.net_pnl)}">${sgn(t.net_pnl)}</td>
    <td class="num ${cls(t.r_multiple)}">${sgn(t.r_multiple, 2)}</td><td class="num dim">${fmt(t.mfe_r, 1)} / ${fmt(t.mae_r, 1)}</td></tr>`).join("");
}

// -------- charts (SVG, hover tooltip) --------
function lineChart(el, vals, labels, o) {
  const W = Math.max(300, el.clientWidth - 20), H = o.h, PL = 58, PR = 10, PT = 10, PB = 16;
  if (!vals.length) { el.innerHTML = ""; return; }
  let mn = Math.min(0, ...vals), mx = Math.max(0, ...vals); if (mx === mn) mx = mn + 1;
  const pad = (mx - mn) * .06; mn -= o.zero ? pad : 0; mx += pad;
  const x = i => PL + (vals.length < 2 ? 0 : i / (vals.length - 1) * (W - PL - PR)), y = v => PT + (mx - v) / (mx - mn) * (H - PT - PB);
  let g = "";
  for (let k = 0; k <= 3; k++) { const v = mn + (mx - mn) * k / 3;
    g += `<line x1="${PL}" x2="${W - PR}" y1="${y(v)}" y2="${y(v)}" stroke="rgba(110,160,255,.08)"/><text x="${PL - 6}" y="${y(v) + 3}" fill="var(--faint)" font-size="9.5" text-anchor="end" font-family="var(--mono)">${sgn(v)}</text>`; }
  g += `<line x1="${PL}" x2="${W - PR}" y1="${y(0)}" y2="${y(0)}" stroke="var(--line2)"/>`;
  const pts = vals.map((v, i) => `${x(i)},${y(v)}`).join(" ");
  if (o.area) g += `<polygon points="${x(0)},${y(0)} ${pts} ${x(vals.length - 1)},${y(0)}" fill="${o.color}" opacity=".12"/>`;
  g += `<polyline points="${pts}" fill="none" stroke="${o.color}" stroke-width="2" stroke-linejoin="round" style="filter:drop-shadow(0 0 4px ${o.color})"/>`;
  if (o.label) g += `<text x="${PL + 4}" y="${H - PB - 4}" fill="var(--faint)" font-size="10">${o.label}</text>`;
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" height="${H}">${g}<line class="xh" x1="0" x2="0" y1="${PT}" y2="${H - PB}" stroke="var(--dim)" stroke-dasharray="2 3" visibility="hidden"/>
    <circle class="dot" r="4" fill="${o.color}" stroke="#04111f" stroke-width="2" visibility="hidden"/></svg>`;
  const svg = el.querySelector("svg"), xh = svg.querySelector(".xh"), dot = svg.querySelector(".dot");
  svg.onmousemove = e => { const rc = svg.getBoundingClientRect(), px = (e.clientX - rc.left) / rc.width * W;
    const i = Math.max(0, Math.min(vals.length - 1, Math.round((px - PL) / (W - PL - PR) * (vals.length - 1))));
    xh.setAttribute("x1", x(i)); xh.setAttribute("x2", x(i)); xh.setAttribute("visibility", "visible");
    dot.setAttribute("cx", x(i)); dot.setAttribute("cy", y(vals[i])); dot.setAttribute("visibility", "visible");
    showTip(e, `${esc(labels[i])}<br><b class="${cls(vals[i])}">₹${sgn(vals[i])}</b>`); };
  svg.onmouseleave = () => { xh.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); hideTip(); };
}
function barChart(el, vals, labels) {
  const W = Math.max(300, el.clientWidth - 20), H = 200, PL = 58, PR = 10, PT = 10, PB = 18;
  if (!vals.length) { el.innerHTML = ""; return; }
  let mn = Math.min(0, ...vals), mx = Math.max(0, ...vals); if (mx === mn) mx = 1;
  const bw = (W - PL - PR) / vals.length, y = v => PT + (mx - v) / (mx - mn) * (H - PT - PB);
  let g = "";
  for (let k = 0; k <= 3; k++) { const v = mn + (mx - mn) * k / 3;
    g += `<line x1="${PL}" x2="${W - PR}" y1="${y(v)}" y2="${y(v)}" stroke="rgba(110,160,255,.08)"/><text x="${PL - 6}" y="${y(v) + 3}" fill="var(--faint)" font-size="9.5" text-anchor="end" font-family="var(--mono)">${sgn(v)}</text>`; }
  vals.forEach((v, i) => { const y0 = y(0), y1 = y(v), w = Math.max(1, bw - 2);
    g += `<rect data-i="${i}" x="${PL + i * bw + 1}" y="${Math.min(y0, y1)}" width="${w}" height="${Math.max(1, Math.abs(y1 - y0))}" rx="${Math.min(3, w / 2)}" fill="${v >= 0 ? "#22d3a6" : "#ff4d7d"}" opacity=".85"/>`;
    g += `<rect data-i="${i}" x="${PL + i * bw}" y="${PT}" width="${bw}" height="${H - PT - PB}" fill="transparent"/>`; });
  g += `<line x1="${PL}" x2="${W - PR}" y1="${y(0)}" y2="${y(0)}" stroke="var(--line2)"/>`;
  [0, vals.length - 1].forEach(i => g += `<text x="${PL + i * bw + bw / 2}" y="${H - 4}" fill="var(--faint)" font-size="9.5" text-anchor="${i ? "end" : "start"}">${labels[i].slice(5)}</text>`);
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" height="${H}">${g}</svg>`;
  el.querySelector("svg").onmousemove = e => { const i = e.target.dataset.i; if (i == null) { hideTip(); return; } showTip(e, `${labels[i]}<br><b class="${cls(vals[i])}">₹${sgn(vals[i])}</b>`); };
  el.querySelector("svg").onmouseleave = hideTip;
}

// =============== pre-market / alerts ===============
function renderPre() {
  $("#pre-table tbody").innerHTML = (S.premarket || []).map(x => `<tr><td><b>${esc(x.symbol)}</b></td><td class="dim">${esc(x.sector)}</td>
    <td class="num">${fmt(x.pdc)}</td><td class="num">${fmt(x.pdh)}</td><td class="num">${fmt(x.pdl)}</td><td class="num">${fmt(x.open)}</td>
    <td class="num ${cls(x.gap)}">${pct(x.gap)}</td><td class="num ${cls(x.chg)}">${pct(x.chg)}</td><td>${x.tags.map(t => `<span class="tag">${esc(t)}</span>`).join("")}</td><td class="num">${fmt(x.wscore, 0)}</td></tr>`).join("");
}
function renderAlerts() {
  const al = S.alerts || [];
  $("#alerts").innerHTML = al.length ? al.slice(0, 14).map(a => `<span class="a" data-id="${esc(a.id)}"><time>${a.t}</time><em>${esc(a.kind || "")}</em>${esc(a.text)}</span>`).join("")
    : `<span class="meta">Ajun alert nahi · score ${S.config ? S.config.alert_score : 70}+ cha navin call, confirmation ani paper trade ithe yetil</span>`;
  $("#alerts").onclick = e => { const a = e.target.closest(".a"); if (a && S.calls.find(c => c.id === a.dataset.id)) { $('.tab[data-tab="cc"]').click(); select(a.dataset.id); } };
  const fresh = al.filter(a => !seenAlerts.has(a.t + a.id)); al.forEach(a => seenAlerts.add(a.t + a.id));
  if (!firstLoad && fresh.length && F.notify) {
    try { const ctx = new AudioContext(), o = ctx.createOscillator(), gn = ctx.createGain(); o.frequency.value = 880; gn.gain.value = .08; o.connect(gn); gn.connect(ctx.destination); o.start(); o.stop(ctx.currentTime + .15); } catch { }
    if ("Notification" in window && Notification.permission === "granted") fresh.slice(0, 3).forEach(a => new Notification("INDRA NSE", { body: a.text }));
  }
}

// =============== main loop ===============
let lastBf = "";
async function load() {
  try { S = await (await fetch("/api/state")).json(); } catch { $("#scaninfo").textContent = "⚠ Server shi sampark nahi (app.py chalu ahe ka?)"; return; }
  if (S.status === "starting") { $("#cards").innerHTML = `<div class="empty">Pahila scan chalu ahe (30-60 sec)…</div>`; setTimeout(load, 4000); return; }
  chartCache = {};
  renderHeader(); renderFeed(); renderDesk(); renderPre(); renderAlerts();
  const c = S.calls.find(x => x.id === selId) || (firstLoad ? filtered()[0] : null);
  if (c) select(c.id);
  const bfKey = JSON.stringify(S.backfill);
  if ($("#view-lab").classList.contains("active") && bfKey !== lastBf) loadLab();
  lastBf = bfKey;
  firstLoad = false;
}
initUI();
load();
setInterval(load, 20000);
