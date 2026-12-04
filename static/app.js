// TRADE NSE - scanner + paper trading dashboard. Nothing here sends orders to a broker.
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const fmt = (x, d = 2) => (x == null || x === "" || isNaN(x)) ? "—" : Number(x).toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });
const pct = (x) => (x == null) ? "—" : `${x > 0 ? "+" : ""}${Number(x).toFixed(2)}%`;
const sgn = (x, d = 0) => (x == null || x === "") ? "—" : `${x > 0 ? "+" : x < 0 ? "−" : ""}${fmt(Math.abs(x), d)}`;
const cls = (x) => x > 0 ? "up" : x < 0 ? "down" : "dim";
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const ALL = ["ORB", "PDH", "VWAP", "FLAG"];
const store = {
  get(k, d) { try { const v = localStorage.getItem("indra." + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("indra." + k, JSON.stringify(v)); } catch { } },
};
const F = { side: store.get("side", 0), score: store.get("score", 60), pass: store.get("pass", false), fresh: store.get("fresh", false),
  conf: store.get("conf", false), paper: store.get("paper", false) };
const AL = { sound: store.get("a.sound", store.get("notify", false) ? "chime" : "off"), voice: store.get("a.voice", ""), what: store.get("a.what", "trades") };
let S = null, SET = null, SETS = { live: null, backtest: null }, DRAFT = null, selId = null, firstLoad = true, seenAlerts = new Set();
let PROFILE = store.get("profile", "live"), H = { book: store.get("h.book", "paper"), mode: store.get("h.mode", "live"), range: store.get("h.range", 30), data: null, key: "" };
let labMode = store.get("labMode", "backtest"), labBook = store.get("labBook", "paper"), LAB = null, optIdx = store.get("optIdx", "NIFTY");
const tip = $("#tip");
function showTip(e, html) { tip.innerHTML = html; tip.style.display = "block";
  tip.style.left = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 10) + "px"; tip.style.top = (e.clientY + 14) + "px"; }
function hideTip() { tip.style.display = "none"; }
function ruleHint(k, n) {
  if (k === 1) return `Trade on the first of the ${n} enabled setups. Most trades, most false signals.`;
  if (k === n) return `All ${n} enabled setups must agree. Very few trades (often none in a day).`;
  return `Trade when ${k} of the ${n} enabled setups agree in the same direction within 60 min.`;
}
function renderRule(el, n, value, onPick, mini) {
  el.style.gridTemplateColumns = `repeat(${n}, 1fr)`;
  el.innerHTML = Array.from({ length: n }, (_, i) => i + 1).map(k => `<button data-v="${k}" class="${k === value ? "on" : ""}" title="${ruleHint(k, n)}"><b>${k}/${n}</b>${mini ? "" :
    `<small>${k === 1 ? "any one" : k === n ? "all agree" : k + " agree"}</small>`}</button>`).join("");
  $$("button", el).forEach(b => b.onclick = () => onPick(+b.dataset.v));
}
const toggleIn = (arr, v) => arr.includes(v) ? arr.filter(x => x !== v) : [...arr, v];

// =============== tabs / filters ===============
function initUI() {
  $$("#f-side button").forEach(b => { b.classList.toggle("on", +b.dataset.v === F.side);
    b.onclick = () => { F.side = +b.dataset.v; store.set("side", F.side); $$("#f-side button").forEach(x => x.classList.toggle("on", x === b)); renderFeed(); }; });
  $$(".tg").forEach(b => { b.classList.toggle("on", F[b.dataset.k]);
    b.onclick = () => { F[b.dataset.k] = !F[b.dataset.k]; store.set(b.dataset.k, F[b.dataset.k]); b.classList.toggle("on"); renderFeed(); }; });
  const sc = $("#f-score"); sc.value = F.score; $("#f-score-v").textContent = F.score;
  sc.oninput = () => { F.score = +sc.value; $("#f-score-v").textContent = F.score; store.set("score", F.score); renderFeed(); };
  initAlerts(); initCal();
  [["#h-book", "book"], ["#h-mode", "mode"], ["#h-range", "range"]].forEach(([id, k]) => $$(id + " button").forEach(b => {
    b.classList.toggle("on", String(H[k]) === b.dataset.v);
    b.onclick = () => { H[k] = k === "range" ? +b.dataset.v : b.dataset.v; store.set("h." + k, H[k]); $$(id + " button").forEach(x => x.classList.toggle("on", x === b)); loadHistory(true); }; }));
  $("#riskbadge").onclick = () => openTab("setup");
  $$(".tab").forEach(t => t.onclick = () => openTab(t.dataset.tab));
  $("#rescan").onclick = async () => { $("#rescan").disabled = true; await fetch("/api/scan", { method: "POST" }); setTimeout(() => { load(); $("#rescan").disabled = false; }, 6000); };
  $("#srcbadge").onclick = () => openTab("setup");
  $$("#lab-mode button").forEach(b => { b.classList.toggle("on", b.dataset.v === labMode);
    b.onclick = () => { labMode = b.dataset.v; store.set("labMode", labMode); $$("#lab-mode button").forEach(x => x.classList.toggle("on", x === b)); loadLab(); }; });
  $$("#lab-book button").forEach(b => { b.classList.toggle("on", b.dataset.v === labBook);
    b.onclick = () => { labBook = b.dataset.v; store.set("labBook", labBook); $$("#lab-book button").forEach(x => x.classList.toggle("on", x === b)); loadLab(); }; });
  $("#lab-from").value = store.get("lab.from", "");
  $("#lab-to").value = store.get("lab.to", "");
  $("#lab-from").onchange = () => { store.set("lab.from", $("#lab-from").value); loadLab(); };
  $("#lab-to").onchange = () => { store.set("lab.to", $("#lab-to").value); loadLab(); };
  $("#lab-rerun").onclick = async () => {
    $("#lab-rerun").textContent = "⟳ Running…";
    const f = $("#lab-from").value, t = $("#lab-to").value;
    const qs = `force=1${f ? "&from=" + encodeURIComponent(f) : ""}${t ? "&to=" + encodeURIComponent(t) : ""}`;
    await fetch(`/api/backfill?${qs}`, { method: "POST" });
    setTimeout(() => $("#lab-rerun").textContent = "⟳ Re-run backtest", 4000); load();
  };
  $("#lab-search").oninput = () => renderLabTable();
  $$("#o-idx button").forEach(b => { b.classList.toggle("on", b.dataset.v === optIdx);
    b.onclick = () => { optIdx = b.dataset.v; store.set("optIdx", optIdx); $$("#o-idx button").forEach(x => x.classList.toggle("on", x === b)); renderOptions(); }; });
  $("#reconnect").onclick = async () => { $("#reconnect").disabled = true; $("#reconnect").textContent = "Connecting…";
    try { await fetch("/api/source/reconnect", { method: "POST" }); } catch { }
    setTimeout(() => { $("#reconnect").disabled = false; $("#reconnect").textContent = "⟳ Reconnect"; load(); }, 2500); };
  initSetup();
  const saved = store.get("tab", "cc"); if (saved !== "cc" && $(`.tab[data-tab="${saved}"]`)) openTab(saved);
}
function openTab(name) {
  $$(".tab").forEach(x => x.classList.toggle("active", x.dataset.tab === name));
  $$(".view").forEach(v => v.classList.toggle("active", v.id === "view-" + name));
  store.set("tab", name);
  if (name === "lab") loadLab();
  if (name === "opt") renderOptions();
  if (name === "setup") { renderSetup(); loadKeyInfo(); }
  if (name === "desk") loadHistory(true);
  if (name === "cal") loadCal();
}
function filtered() {
  if (!S) return [];
  const rule = SET ? SET.stock_min_setups : 1;
  return S.calls.filter(c => (!F.side || c.side === F.side) && c.score >= F.score && (!F.fresh || c.fresh) && (!F.conf || c.n >= rule)
    && (!F.pass || c.guard.every(g => g.ok)) && (!F.paper || (c.paper && c.paper.status === "TAKEN")));
}

// =============== settings (live + backtest profiles) ===============
async function saveSettings(patch, msgEl, profile = PROFILE) {
  try {
    const r = await fetch("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...patch, profile }) });
    const saved = await r.json();
    SETS[profile] = saved;
    if (profile === "live") SET = saved;
    if (profile === PROFILE) DRAFT = JSON.parse(JSON.stringify(saved));
    if (msgEl) { msgEl.textContent = profile === "live" ? "Saved." : "Backtest settings saved."; setTimeout(() => msgEl.textContent = "", 4000); }
    if (profile === "live") await load();
    renderOptionsRule(); renderSetup();
  } catch { if (msgEl) msgEl.textContent = "Could not save (is the scanner running?)"; }
}
function ruleButtons(el, value, onPick) {
  $$("button", el).forEach(b => { b.classList.toggle("on", +b.dataset.v === value); b.onclick = () => onPick(+b.dataset.v); });
}
function setupChips(el, active, onToggle) {
  el.innerHTML = ALL.map(s => `<button class="chip ${active.includes(s) ? "on" : ""}" data-v="${s}">${s}</button>`).join("");
  $$("button", el).forEach(b => b.onclick = () => onToggle(b.dataset.v));
}
function renderOptionsRule() {
  if (!SET) return;
  const n = (SET.opt_setups || ALL).length;
  renderRule($("#o-rule"), n, SET.opt_min_setups, v => saveSettings({ opt_min_setups: v }, null, "live"), false);
  setupChips($("#o-setups"), SET.opt_setups || ALL, v => { const a = toggleIn(SET.opt_setups || ALL, v); if (a.length) saveSettings({ opt_setups: a }, null, "live"); });
  $("#o-rule-hint").textContent = ruleHint(SET.opt_min_setups, n);
}
let brokerTab = "alice", KEYS = null;
async function loadKeyInfo() {
  try {
    KEYS = await (await fetch("/api/source/keys")).json();
    $$("#b-active button").forEach(b => b.classList.toggle("on", b.dataset.v === (KEYS.active_broker || "auto")));
    renderBrokerKeyNote();
  } catch { $("#k-info").textContent = ""; }
}
function renderBrokerKeyNote() {
  if (!KEYS) return;
  const info = KEYS[brokerTab] || {};
  const saved = ["alice", "dhan", "kotak"].filter(b => KEYS[b] && KEYS[b].has_key).map(b => b.toUpperCase());
  $("#k-info").textContent = info.has_key
    ? `${brokerTab.toUpperCase()} saved (${info.user_id || info.client_id || info.ucc || "key"} ${info.key_hint || ""}). Saved: ${saved.join(", ") || "none"}.`
    : `No ${brokerTab.toUpperCase()} key saved. Saved: ${saved.join(", ") || "none (using free Yahoo)"}.`;
}
function initSetup() {
  $$("#s-profile button").forEach(b => b.onclick = () => {
    PROFILE = b.dataset.v; store.set("profile", PROFILE);
    const src = SETS[PROFILE] || SET;
    if (src) DRAFT = JSON.parse(JSON.stringify(src));
    renderSetup();
  });
  $("#s-copy").onclick = async () => {
    const other = PROFILE === "live" ? "backtest" : "live";
    const r = await (await fetch("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ profile: PROFILE, copy_from: other }) })).json();
    SETS[PROFILE] = r; if (PROFILE === "live") SET = r;
    DRAFT = JSON.parse(JSON.stringify(r)); renderSetup();
    $("#s-msg").textContent = `Copied from ${other}.`;
  };
  $("#s-save").onclick = () => saveSettings(DRAFT, $("#s-msg"), PROFILE);
  $("#s-save-bf").onclick = async () => { await saveSettings(DRAFT, $("#s-msg"), "backtest"); await fetch("/api/backfill?force=1", { method: "POST" }); $("#s-msg").textContent = "Saved & backtest started…"; load(); };
  $("#s-score").oninput = e => { DRAFT.stock_min_score = +e.target.value; $("#s-score-v").textContent = e.target.value; };
  $("#s-stocks").onchange = e => DRAFT.stocks_enabled = e.target.checked;
  $("#s-options").onchange = e => DRAFT.options_enabled = e.target.checked;
  $("#s-loss").onchange = e => DRAFT.opt_daily_loss = +e.target.value || 0;
  $$("#b-tabs button").forEach(b => b.onclick = () => {
    brokerTab = b.dataset.v;
    $$("#b-tabs button").forEach(x => x.classList.toggle("on", x === b));
    $$(".bform").forEach(f => f.hidden = f.id !== "b-form-" + brokerTab);
    renderBrokerKeyNote();
  });
  $$("#b-active button").forEach(b => b.onclick = async () => {
    const ab = b.dataset.v;
    $$("#b-active button").forEach(x => x.classList.toggle("on", x === b));
    const r = await (await fetch("/api/source/keys", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ active_broker: ab }) })).json();
    KEYS = r; renderBrokerKeyNote(); setTimeout(load, 1200);
  });
  $("#k-save").onclick = async () => {
    let payload = { broker: brokerTab };
    if (brokerTab === "alice") payload = { ...payload, ALICE_USER_ID: $("#k-alice-uid").value.trim(), ALICE_API_KEY: $("#k-alice-key").value.trim() };
    else if (brokerTab === "dhan") payload = { ...payload, DHAN_CLIENT_ID: $("#k-dhan-cid").value.trim(), DHAN_ACCESS_TOKEN: $("#k-dhan-tok").value.trim() };
    else payload = { ...payload, KOTAK_CONSUMER_KEY: $("#k-kotak-ck").value.trim(), KOTAK_MOBILE: $("#k-kotak-mob").value.trim(), KOTAK_UCC: $("#k-kotak-ucc").value.trim(), KOTAK_MPIN: $("#k-kotak-mpin").value.trim(), KOTAK_TOTP: $("#k-kotak-totp").value.trim() };
    $("#k-save").disabled = true; $("#k-save").textContent = "Saving…";
    try {
      const r = await (await fetch("/api/source/keys", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) })).json();
      KEYS = r;
      ["#k-alice-key", "#k-dhan-tok", "#k-kotak-ck", "#k-kotak-mpin", "#k-kotak-totp"].forEach(id => $(id).value = "");
      $("#k-info").textContent = r.error ? `⚠ ${r.error}` : (r.status ? r.status.msg : "Saved.");
      setTimeout(load, 1500);
    } catch { $("#k-info").textContent = "Could not save key."; }
    $("#k-save").disabled = false; $("#k-save").textContent = "Save & connect";
  };
  $("#k-clear").onclick = async () => {
    const r = await (await fetch("/api/source/keys", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ broker: brokerTab, clear: true }) })).json();
    KEYS = r;
    $$("#b-form-" + brokerTab + " input").forEach(i => i.value = "");
    renderBrokerKeyNote(); setTimeout(load, 1500);
  };
}
function renderSetup() {
  $("#view-setup").classList.toggle("bt", PROFILE === "backtest");
  $$("#s-profile button").forEach(b => b.classList.toggle("on", b.dataset.v === PROFILE));
  $("#s-prof-note").textContent = PROFILE === "backtest"
    ? "Editing backtest settings. Today's paper trading is not touched."
    : "Editing live paper trading settings.";
  $("#s-copy").textContent = PROFILE === "backtest" ? "Copy from Live" : "Copy from Backtest";
  $("#s-save").textContent = PROFILE === "backtest" ? "Save backtest settings" : "Save live settings";
  $("#s-save-bf").hidden = PROFILE !== "backtest";
  const src = (S && S.source) || {};
  const box = $("#src-status");
  const liveNames = { alice: "● Alice Blue connected", dhan: "● Dhan connected", kotak: "● Kotak Neo connected", demo: "DEMO data" };
  box.className = "src-status " + (["alice", "dhan", "kotak"].includes(src.source) ? "ok" : src.ok === false ? "bad" : "");
  box.innerHTML = `<b>${liveNames[src.source] || "● Free Yahoo data"}</b><br>${esc(src.msg || "")}`;
  if (!DRAFT) return;
  const stSet = DRAFT.stock_setups || ALL, opSet = DRAFT.opt_setups || ALL;
  setupChips($("#s-st-setups"), stSet, v => { const a = toggleIn(stSet, v); if (a.length) { DRAFT.stock_setups = a; DRAFT.stock_min_setups = Math.min(DRAFT.stock_min_setups, a.length); renderSetup(); } });
  renderRule($("#s-st-rule"), stSet.length, DRAFT.stock_min_setups, v => { DRAFT.stock_min_setups = v; renderSetup(); }, false);
  setupChips($("#s-op-setups"), opSet, v => { const a = toggleIn(opSet, v); if (a.length) { DRAFT.opt_setups = a; DRAFT.opt_min_setups = Math.min(DRAFT.opt_min_setups, a.length); renderSetup(); } });
  renderRule($("#s-op-rule"), opSet.length, DRAFT.opt_min_setups, v => { DRAFT.opt_min_setups = v; renderSetup(); }, false);
  $("#s-stocks").checked = DRAFT.stocks_enabled; $("#s-options").checked = DRAFT.options_enabled;
  $("#s-score").value = DRAFT.stock_min_score; $("#s-score-v").textContent = DRAFT.stock_min_score;
  $$("#s-idx .chip").forEach(b => { b.classList.toggle("on", DRAFT.option_indices.includes(b.dataset.v));
    b.onclick = () => { DRAFT.option_indices = toggleIn(DRAFT.option_indices, b.dataset.v); renderSetup(); }; });
  [["#s-strike", "strike_shift"], ["#s-st-risk", "stock_risk_pct"], ["#s-risk", "opt_risk_pct"], ["#s-maxlots", "opt_max_lots"], ["#s-maxt", "opt_max_trades"]].forEach(([id, k]) =>
    ruleButtons($(id), DRAFT[k], v => { DRAFT[k] = v; renderSetup(); }));
  const cap = (S && S.config && S.config.capital) || 100000;
  $("#s-st-risk-amt").textContent = `= ₹${fmt(cap * (DRAFT.stock_risk_pct || 1) / 100, 0)} per trade`;
  $("#s-risk-amt").textContent = `(₹${fmt(cap * (DRAFT.opt_risk_pct || 5) / 100, 0)} max)`;
  if (document.activeElement !== $("#s-loss")) $("#s-loss").value = DRAFT.opt_daily_loss;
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
  const src = S.source || {}, demo = src.source === "demo", isLive = ["alice", "dhan", "kotak"].includes(src.source);
  const sb = $("#srcbadge");
  const liveLabel = { alice: "● ALICE BLUE LIVE", dhan: "● DHAN LIVE", kotak: "● KOTAK NEO LIVE" };
  sb.textContent = liveLabel[src.source] || (demo ? "DEMO DATA" : "YAHOO · 15 MIN LATE");
  sb.className = "badge src " + (isLive ? "alice" : src.ok === false ? "warnb" : demo ? "warnb" : "yahoo");
  sb.title = src.msg || "";
  const m = $("#market"); m.textContent = h.market || "…"; m.className = "badge " + ((h.market || "").startsWith("LIVE") ? "live" : "");
  const st = SET || {}, sr = st.stock_risk_pct ?? 1, or = st.opt_risk_pct ?? 5;
  const rb = $("#riskbadge"); rb.textContent = `RISK STK ${sr}% · OPT ${or}%`; rb.className = "badge risk" + (sr > 3 || or > 3 ? " hi" : "");
  $("#datatime").innerHTML = h.data_time ? `Data <b>${h.data_time}</b> · ${h.session}` : "Data —";
  $("#scaninfo").textContent = S.status === "error" ? `⚠ ${S.error}` : `Scan #${S.scan_no} @ ${S.scanned_at || "—"} · ${h.universe || ""}`;
  const bf = S.backfill || {};
  $("#bfchip").textContent = bf.status === "running" ? `◴ Backtest ${bf.done}/${bf.total}` : bf.status === "download" ? "◴ Loading 60-day data…" : "";
}

// =============== feed ===============
function ring(score, size = 38) {
  const r = size / 2 - 3, c = 2 * Math.PI * r, col = score >= 85 ? "var(--up)" : score >= 75 ? "var(--cyan)" : score >= 65 ? "var(--amber)" : "var(--faint)";
  return `<div class="ring" style="width:${size}px;height:${size}px"><svg width="${size}" height="${size}"><circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke="rgba(110,160,255,.15)" stroke-width="3"/>
    <circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke="${col}" stroke-width="3" stroke-linecap="round" stroke-dasharray="${c * score / 100} ${c}" style="filter:drop-shadow(0 0 4px ${col})"/></svg><b>${score}</b></div>`;
}
function dots(n) { return `<span class="dots">${[0, 1, 2, 3].map(i => `<i class="${i < n ? "on" : ""}"></i>`).join("")}</span>`; }
const stLabel = s => s === "OPEN" ? "OPEN" : s === "EOD" ? "DAY END" : s;
function paperBadge(p) {
  if (!p || !p.status) return "";
  if (p.status === "TAKEN" && p.trade) return `<span class="pb TAKEN">PAPER ${p.trade.status === "OPEN" ? "OPEN" : sgn(p.trade.net_pnl) + "₹"}</span>`;
  return `<span class="pb ${p.status}" title="${esc(p.reason || "")}">${p.status}</span>`;
}
function renderFeed() {
  const stSet = (SET && SET.stock_setups) || ALL, rule = SET ? SET.stock_min_setups : 1;
  renderRule($("#f-rule"), stSet.length, rule, v => saveSettings({ stock_min_setups: v }, null, "live"), true);
  const rows = filtered();
  $("#count").textContent = rows.length;
  $("#feedmeta").textContent = S ? `/ ${S.calls.length} · ${S.calls.filter(c => c.n >= rule).length} meet ${rule}/${stSet.length}` : "";
  if (!rows.length) { $("#cards").innerHTML = `<div class="empty">${S ? "No calls match these filters" : "Scanning…"}</div>`; return; }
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
  const c = S.calls.find(x => x.id === id);
  $$("#sp-pos tr").forEach(r => r.classList.toggle("sel", r.dataset.cid === id));
  if (!c) return;
  renderStage(c); renderSide(c);
}
function renderStockPositions() {
  const p = S.paper || {}, s = p.summary || {}, stSet = (SET && SET.stock_setups) || ALL, rule = SET ? SET.stock_min_setups : 1;
  const tr = [...(p.trades || [])].sort((a, b) => (a.status === "OPEN" ? 0 : 1) - (b.status === "OPEN" ? 0 : 1));
  $("#sp-meta").textContent = `rule ${rule}/${stSet.length} · ${tr.length} trades · ${s.open || 0} open`;
  $("#sp-pnl").innerHTML = [
    ["Today P&L", `₹${sgn(s.net)}`, cls(s.net)], ["Open", s.open || 0, ""],
    ["Closed", s.closed || 0, ""], ["Charges", `₹${fmt(s.charges, 0)}`, "dim"],
  ].map(([a, b, c]) => `<div class="pk"><small>${a}</small><b class="${c}">${b}</b></div>`).join("");
  const cidByTid = {};
  (S.calls || []).forEach(c => { if (c.paper && c.paper.trade_id) cidByTid[c.paper.trade_id] = c.id; });
  $("#sp-empty").hidden = tr.length > 0;
  $("#sp-pos").innerHTML = tr.map(t => {
    const px = t.status === "OPEN" ? (t.ltp ?? t.entry) : (t.avg_exit ?? t.entry);
    const cid = cidByTid[t.trade_id] || "";
    const t1Done = (t.legs || "").includes("T1");
    return `<tr data-cid="${esc(cid)}" class="${cid && cid === selId ? "sel" : ""}">
      <td><b>${esc(t.symbol)}</b><small>${esc(t.sector)} · ${t.entry_time}</small></td>
      <td><span class="pill ${t.side === "BUY" ? "b" : "s"}">${t.side}</span> <span style="font:11px var(--mono)">${esc(t.setups)}</span></td>
      <td class="num">${fmt(t.entry)}</td>
      <td class="num ${cls((px - t.entry) * (t.side === "BUY" ? 1 : -1))}" title="${esc(t.legs || "")}">${fmt(px)}<small>${esc(t.status === "OPEN" ? "live" : t.exit_reason)}</small></td>
      <td class="num"><span class="down">${fmt(t.sl)}</span> / <span class="up">${fmt(t.t1)}</span> / <span class="up">${fmt(t.t2)}</span>${t1Done && t.status === "OPEN" ? "<small>half out, SL at entry</small>" : ""}</td>
      <td class="num">${t.qty}</td>
      <td class="num ${cls(t.net_pnl)}"><b>${sgn(t.net_pnl)}</b><small>${sgn(t.r_multiple, 2)}R</small></td>
      <td><span class="st ${t.result}">${t.result}</span></td></tr>`;
  }).join("");
  $("#sp-pos").onclick = e => { const r = e.target.closest("tr"); if (r && r.dataset.cid) select(r.dataset.cid); };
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
      <div class="sub">${esc(c.sector)} · first trigger ${c.time} · last confirmation ${c.asof_time}${c.sector_chg != null ? ` · sector ${pct(c.sector_chg)}` : ""}</div></div>
      <div class="px">${fmt(c.last)}<small class="${cls(c.chg)}">${pct(c.chg)} today</small></div></div>
    <div class="timeline">${c.setups.map((s, i) => `${i ? '<span class="ln"></span>' : ""}<span class="tl"><b>${s.setup}</b> ${s.time} <span class="dim">(${s.score})</span></span>`).join("")}</div>
    <div class="chart" id="chart"><div class="empty">Loading chart…</div></div>
    <div class="legend"><span><i style="background:var(--amber)"></i>VWAP</span><span><i style="background:var(--cyan)"></i>Entry</span><span><i style="background:var(--down)"></i>SL zone</span>
      <span><i style="background:var(--up)"></i>T1 / T2 zone</span><span><i style="background:var(--faint)"></i>PDH/PDL · ORH/ORL</span><span>◆ setup trigger</span><span>● paper entry/exit</span></div>
    <div class="tiles">
      <div class="tile"><small>Entry</small><b class="cy">${fmt(p.entry)}</b></div><div class="tile"><small>Stop loss</small><b class="down">${fmt(p.sl)}</b></div>
      <div class="tile"><small>Target 1 · ${S.config.t1_r}R</small><b class="up">${fmt(p.t1)}</b></div><div class="tile"><small>Target 2 · ${S.config.t2_r}R</small><b class="up">${fmt(p.t2)}</b></div>
      <div class="tile"><small>Qty · ${S.config.risk_pct}% risk</small><b>${p.qty}</b></div><div class="tile"><small>Risk ₹</small><b>${fmt(p.risk_amt, 0)} <span class="dim" style="font-size:11px">${p.risk_pct}%</span></b></div>
    </div>
    <div class="s-grid"><div id="radar"></div><div>
      <div class="parts">${parts.map(([n, v, m]) => `<span>${n}</span><span class="bar"><span style="width:${v / m * 100}%"></span></span><span class="num">${fmt(v, 0)}/${m}</span>`).join("")}</div>
      <p class="meta" style="margin:10px 0 0">Best setup ${c.best_score} ${bonus.length ? "· " + bonus.join(" · ") : ""} = <b style="color:var(--text)">${c.score}</b><br>
        RVOL ${fmt(c.rvol, 2)}x · vs Nifty ${sgn(c.rs, 2)}% · room to next level ${c.room_r >= 3.5 ? "3R+" : fmt(c.room_r, 1) + "R"} · result so far <span class="st ${c.status}">${stLabel(c.status)}</span> ${sgn(c.r_now, 1)}R</p>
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
// generic candle chart used by stocks and index
function candleSVG(el, d, o) {
  const W = Math.max(320, el.clientWidth - 16), H = o.h || 330, VOLH = d.v ? 46 : 0, PR = 64, PT = 16, PB = 18;
  const n = d.c.length;
  const lv = Object.entries(d.levels || {}).filter(([, v]) => v != null);
  let lo = Math.min(...d.l), hi = Math.max(...d.h); const span0 = hi - lo;
  [...(o.extra || []), ...lv.map(x => x[1])].forEach(v => { if (v > lo - span0 * .7 && v < hi + span0 * .7) { lo = Math.min(lo, v); hi = Math.max(hi, v); } });
  const pad = (hi - lo) * .04; lo -= pad; hi += pad;
  const cw = (W - PR) / Math.max(n, o.slots || n), y = v => PT + (hi - v) / (hi - lo) * (H - VOLH - PT - PB), x = i => i * cw + cw / 2;
  let g = `<defs><linearGradient id="gup" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#22d3a6" stop-opacity=".22"/><stop offset="1" stop-color="#22d3a6" stop-opacity=".04"/></linearGradient>
    <linearGradient id="gdn" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#ff4d7d" stop-opacity=".22"/><stop offset="1" stop-color="#ff4d7d" stop-opacity=".06"/></linearGradient></defs>`;
  for (let k = 0; k <= 4; k++) { const v = lo + (hi - lo) * k / 4;
    g += `<line x1="0" x2="${W - PR}" y1="${y(v)}" y2="${y(v)}" stroke="rgba(110,160,255,.08)"/><text x="${W - PR + 5}" y="${y(v) + 3}" fill="var(--faint)" font-size="10" font-family="var(--mono)">${fmt(v, v > 9999 ? 0 : 2)}</text>`; }
  d.t.forEach((t, i) => { if (i === 0 || (t.endsWith(":15") && ["10", "11", "12", "13", "14", "15"].some(hh => t.startsWith(hh))))
    g += `<text x="${i === 0 ? 2 : x(i)}" y="${H - 4}" fill="var(--faint)" font-size="10" text-anchor="${i === 0 ? "start" : "middle"}">${t}</text>`; });
  (o.zones || []).forEach(z => { const x0 = x(z.i) - cw / 2, x1 = z.end != null ? x(z.end) : W - PR;
    g += `<rect x="${x0}" y="${Math.min(y(z.a), y(z.b))}" width="${Math.max(0, x1 - x0)}" height="${Math.abs(y(z.a) - y(z.b))}" fill="url(#${z.up ? "gup" : "gdn"})"/>`; });
  lv.forEach(([k, v]) => { if (v < lo || v > hi) return;
    g += `<line x1="0" x2="${W - PR}" y1="${y(v)}" y2="${y(v)}" stroke="var(--faint)" stroke-dasharray="2 5"/><text x="4" y="${y(v) - 3}" fill="var(--faint)" font-size="9">${k}</text>`; });
  if (d.v) { const vmax = Math.max(...d.v) || 1; d.v.forEach((v, i) => { const hh = v / vmax * (VOLH - 8);
    g += `<rect x="${x(i) - cw * .34}" y="${H - PB - hh}" width="${Math.max(1, cw * .68)}" height="${hh}" rx="1" fill="${d.c[i] >= d.o[i] ? "#22d3a6" : "#ff4d7d"}" opacity=".28"/>`; }); }
  for (let i = 0; i < n; i++) { const col = d.c[i] >= d.o[i] ? "#22d3a6" : "#ff4d7d", yo = y(d.o[i]), yc = y(d.c[i]);
    g += `<line x1="${x(i)}" x2="${x(i)}" y1="${y(d.h[i])}" y2="${y(d.l[i])}" stroke="${col}" stroke-width="1"/>
      <rect x="${x(i) - cw * .32}" y="${Math.min(yo, yc)}" width="${Math.max(1, cw * .64)}" height="${Math.max(1, Math.abs(yc - yo))}" rx="1" fill="${col}"/>`; }
  g += `<polyline points="${d.vwap.map((v, i) => `${x(i)},${y(v)}`).join(" ")}" fill="none" stroke="var(--amber)" stroke-width="1.6" style="filter:drop-shadow(0 0 3px rgba(251,191,36,.6))"/>`;
  (o.lines || []).forEach(L => { if (L.v < lo || L.v > hi) return; const x0 = L.i != null ? x(L.i) : 0, x1 = L.end != null ? x(L.end) : W - PR;
    g += `<line x1="${x0}" x2="${x1}" y1="${y(L.v)}" y2="${y(L.v)}" stroke="${L.col}" stroke-width="1.3" stroke-dasharray="${L.dash || ""}"/>`;
    if (L.label) g += `<rect x="${W - PR + 1}" y="${y(L.v) - 8}" width="${PR - 2}" height="16" rx="4" fill="${L.col}"/><text x="${W - PR + 5}" y="${y(L.v) + 4}" fill="#04111f" font-size="10" font-weight="700" font-family="var(--mono)">${L.label}</text>`; });
  (o.marks || []).forEach(m => { const i = d.t.indexOf(m.time); if (i < 0) return; const yy = m.side > 0 ? y(d.l[i]) + 12 : y(d.h[i]) - 12;
    g += `<path d="M${x(i)} ${yy - 5} l5 5 -5 5 -5 -5z" fill="var(--cyan)" style="filter:drop-shadow(0 0 4px var(--cyan))"/>
      <text x="${x(i)}" y="${m.side > 0 ? yy + 18 : yy - 9}" fill="var(--cyan)" font-size="9" font-weight="700" text-anchor="middle" font-family="var(--mono)">${m.label}</text>`; });
  (o.dots || []).forEach(p => { const i = d.t.indexOf(p.time); if (i < 0) return;
    g += p.ring ? `<circle cx="${x(i)}" cy="${y(p.v)}" r="5" fill="none" stroke="${p.col || "#fff"}" stroke-width="2"/>` : `<circle cx="${x(i)}" cy="${y(p.v)}" r="4.5" fill="${p.col}" stroke="#04111f" stroke-width="1.5"/>`;
    if (p.tag) g += `<rect x="${Math.min(x(i) + 7, W - PR - 128)}" y="${y(p.v) - 22}" width="122" height="16" rx="4" fill="#22d3a6"/><text x="${Math.min(x(i) + 11, W - PR - 124)}" y="${y(p.v) - 10}" fill="#04111f" font-size="10" font-weight="700" font-family="var(--mono)">${p.tag}</text>`; });
  const hid = "h" + Math.random().toString(36).slice(2, 7);
  el.innerHTML = `<div class="hover" id="${hid}">${esc(o.title || "")}</div><svg viewBox="0 0 ${W} ${H}" height="${H}">${g}
    <line class="xh" x1="0" x2="0" y1="${PT}" y2="${H - PB}" stroke="var(--dim)" stroke-dasharray="2 3" visibility="hidden"/></svg>`;
  const svg = $("svg", el), xh = $(".xh", el), hv = $("#" + hid);
  svg.onmousemove = e => { const rc = svg.getBoundingClientRect(), i = Math.floor((e.clientX - rc.left) / rc.width * W / cw);
    if (i < 0 || i >= n) return; xh.setAttribute("x1", x(i)); xh.setAttribute("x2", x(i)); xh.setAttribute("visibility", "visible");
    hv.innerHTML = `${d.t[i]}  O ${fmt(d.o[i])}  H ${fmt(d.h[i])}  L ${fmt(d.l[i])}  C <b class="${cls(d.c[i] - d.o[i])}">${fmt(d.c[i])}</b>  VWAP ${fmt(d.vwap[i])}`; };
  svg.onmouseleave = () => { xh.setAttribute("visibility", "hidden"); hv.textContent = o.title || ""; };
}
async function drawChart(c) {
  let d = chartCache[c.symbol];
  if (!d) { const r = await fetch(`/api/chart/${encodeURIComponent(c.symbol)}`);
    if (!r.ok) { $("#chart").innerHTML = `<div class="empty">No chart data</div>`; return; } d = chartCache[c.symbol] = await r.json(); }
  if (selId !== c.id) return;
  const p = c.plan, si = d.t.indexOf(c.time), dotsArr = [];
  (d.trades || []).forEach(t => { dotsArr.push({ time: t.entry_time, v: t.entry, ring: true });
    (t.legs || "").split(" | ").filter(Boolean).forEach(l => { const [tm, rs, qp] = l.split(" "); dotsArr.push({ time: tm, v: +qp.split("@")[1], col: rs.startsWith("T") ? "#22d3a6" : rs === "SL" ? "#ff4d7d" : "#8b9bbd" }); }); });
  candleSVG($("#chart"), d, {
    title: `${c.symbol} · 5 min`, extra: [p.sl, p.t1, p.t2],
    zones: si >= 0 ? [{ i: si, a: p.entry, b: p.t2, up: true }, { i: si, a: p.entry, b: p.sl, up: false }] : [],
    lines: si >= 0 ? [{ i: si, v: p.entry, col: "#38bdf8", label: `Entry ${fmt(p.entry, 1)}` }, { i: si, v: p.sl, col: "#ff4d7d", dash: "5 3", label: `SL ${fmt(p.sl, 1)}` },
      { i: si, v: p.t1, col: "#22d3a6", dash: "5 3", label: `T1 ${fmt(p.t1, 1)}` }, { i: si, v: p.t2, col: "#22d3a6", dash: "2 3", label: `T2 ${fmt(p.t2, 1)}` }] : [],
    marks: c.setups.map(s => ({ time: s.time, side: c.side, label: s.setup })), dots: dotsArr,
  });
}

// =============== side (right) ===============
let mcCache = {}, tmCache = {};
function renderSide(c) {
  const pp = c.paper || {}, ok = c.guard.every(g => g.ok), stSet = (SET && SET.stock_setups) || ALL, rule = SET ? SET.stock_min_setups : 1, minScore = SET ? SET.stock_min_score : 70;
  let paperHtml = "";
  if (pp.status === "TAKEN" && pp.trade) {
    const t = (S.paper.trades || []).find(x => x.trade_id === pp.trade_id) || {};
    paperHtml = `<div class="verdict TAKEN"><b>◉ PAPER TRADE</b> · ${esc(t.setups || "")} · entry ${t.entry_time} at ${fmt(t.entry)} · qty ${t.qty}
      <div class="legs">${(t.legs || "open…").split(" | ").map(esc).join("<br>")}</div>
      <div style="margin-top:6px">Net <b class="${cls(t.net_pnl)}">₹${sgn(t.net_pnl)}</b> (${sgn(t.r_multiple, 2)}R) · charges ₹${fmt(t.charges, 0)} <span class="st ${t.result}">${t.result}</span></div></div>`;
  } else if (pp.status) {
    paperHtml = `<div class="verdict ${pp.status}"><b>${pp.status === "BLOCK" ? "✕ BLOCKED" : pp.status === "WAITING" ? "◴ WAITING" : "– SKIPPED"}</b> · ${esc(pp.reason || "")}</div>`;
  }
  $("#side").innerHTML = `
    <div class="glass box"><h3>Time Machine <span>10,000 simulations</span></h3><div id="mc"><div class="empty">Simulating…</div></div></div>
    <div class="glass box"><h3>History replay <span>this setup, last ~60 days</span></h3><div id="tm"><div class="empty">Checking history…</div></div></div>
    <div class="glass box"><h3>Risk Guard <span class="${ok ? "up" : "down"}">${ok ? "PASS ✓" : "BLOCK ✕"}</span></h3>
      <ul class="checks">${c.guard.map(g => `<li class="${g.ok ? "ok" : "bad"}"><i>${g.ok ? "✓" : "✕"}</i>${esc(g.t)}</li>`).join("")}
        <li class="${c.n >= rule ? "ok" : "bad"}"><i>${c.n >= rule ? "✓" : "✕"}</i>Setups ${c.n} (rule needs ${rule}/${stSet.length})</li>
        <li class="${c.score >= minScore ? "ok" : "bad"}"><i>${c.score >= minScore ? "✓" : "✕"}</i>Score ${c.score} (paper minimum ${minScore})</li></ul>
      ${paperHtml}</div>`;
  loadMC(c); loadTM(c);
}
async function loadMC(c) {
  let m = mcCache[c.id];
  if (!m) { try { m = await (await fetch(`/api/mc?id=${encodeURIComponent(c.id)}`)).json(); } catch (e) { m = { error: String(e) }; } if (!m.error) mcCache[c.id] = m; }
  if (selId !== c.id) return;
  const box = $("#mc");
  if (m.error) { box.innerHTML = `<div class="warn">${esc(m.error)}</div><p class="meta">The simulation starts once the 60-day history has loaded (see Performance Lab).</p>`; return; }
  box.innerHTML = `<div class="mc-bar"><div style="width:${m.t1_pct}%;background:var(--up)">${m.t1_pct >= 12 ? m.t1_pct + "%" : ""}</div>
      <div style="width:${m.none_pct}%;background:#56668a">${m.none_pct >= 12 ? m.none_pct + "%" : ""}</div>
      <div style="width:${m.sl_pct}%;background:var(--down)">${m.sl_pct >= 12 ? m.sl_pct + "%" : ""}</div></div>
    <div class="mc-leg"><div><b class="up">${m.t1_pct}%</b><small>T1 first</small></div><div><b class="dim">${m.none_pct}%</b><small>neither</small></div><div><b class="down">${m.sl_pct}%</b><small>SL first</small></div></div>
    <div class="mc-exp">Expected: <b class="${cls(m.exp_r)}">${sgn(m.exp_r, 2)}R</b> · from ${m.days} days × ${m.bars} candles · ${m.n.toLocaleString("en-IN")} runs.<br>
    <span class="dim">An estimate, not a forecast. News and results are not included.</span></div>`;
}
async function loadTM(c) {
  const s0 = c.setups[0].setup, key = `${c.symbol}/${s0}/${c.side}`;
  let t = tmCache[key];
  if (!t) { try { const r = await fetch(`/api/timemachine/${encodeURIComponent(c.symbol)}/${s0}/${c.side > 0 ? "buy" : "sell"}`); const tx = await r.text();
    try { t = JSON.parse(tx); } catch { t = { error: `Server error (${r.status})` }; } } catch (e) { t = { error: String(e) }; } if (!t.error) tmCache[key] = t; }
  if (selId !== c.id) return;
  const box = $("#tm"); if (t.error) { box.innerHTML = `<div class="warn">${esc(t.error)}</div>`; return; }
  const th = t.this; let h = `<div class="meta" style="margin-bottom:8px">${s0} ${c.side > 0 ? "BUY" : "SELL"} · ${esc(c.symbol)} · ${t.days} days</div>`;
  if (!th.n) h += `<div class="warn">This setup never appeared on this stock.</div>`;
  else { if (!th.enough) h += `<div class="warn">Only ${th.n} examples (fewer than 20), not reliable.</div>`;
    h += `<div class="kv"><div><b>${th.n}</b><small>times</small></div><div><b class="${th.win_pct >= 50 ? "up" : "down"}">${th.win_pct}%</b><small>win</small></div>
      <div><b class="${cls(th.avg_r)}">${sgn(th.avg_r, 2)}</b><small>avg R</small></div><div><b class="${cls(th.total_r)}">${sgn(th.total_r, 1)}</b><small>total R</small></div></div>
      <div class="sq">${th.last.map(x => `<span title="${x.date} ${x.time} ${x.status}" style="background:${x.r > 0 ? "var(--up-bg)" : "var(--down-bg)"};color:${x.r > 0 ? "var(--up)" : "var(--down)"}">${sgn(Math.round(x.r * 10) / 10, 1)}</span>`).join("")}</div>`; }
  h += `<table class="mini"><tr><th>All setups on this stock</th><th>n</th><th>Win%</th><th>Avg R</th></tr>${Object.entries(t.all_setups).filter(([, v]) => v.n).map(([k, v]) =>
    `<tr><td>${k}</td><td>${v.n}</td><td class="${v.win_pct >= 50 ? "up" : "down"}">${v.win_pct}</td><td class="${cls(v.avg_r)}">${sgn(v.avg_r, 2)}</td></tr>`).join("")}</table>`;
  box.innerHTML = h;
}

// =============== options desk ===============
function renderOptions() {
  if (!S) return;
  renderOptionsRule();
  const all = S.options || {}, o = all[optIdx];
  const st = SET || {};
  $("#o-kv").innerHTML = `<span>Contract</span><span>BUY → CE · SELL → PE</span><span>Strike</span><span>${["1 OTM", "ATM", "1 ITM"][(st.strike_shift ?? 0) + 1] || "ATM"}</span>
    <span>Position size</span><span>${st.opt_risk_pct ?? 5}% risk (max ${st.opt_max_lots ?? 10} lots)</span><span>Stop loss</span><span>index structure</span><span>Targets</span><span>T1 1.5R · T2 3R (index)</span>
    <span>Square-off</span><span>${S.config ? S.config.square_off : "15:15"}</span><span>Max trades</span><span>${st.opt_max_trades ?? 2} / index / day</span><span>Daily loss stop</span><span>₹${fmt(st.opt_daily_loss, 0)}</span>`;
  if (all._error) { $("#o-chart").innerHTML = `<div class="empty">⚠ ${esc(all._error)}</div>`; return; }
  if (!o) { $("#o-chart").innerHTML = `<div class="empty">${st.options_enabled === false ? "Index options are switched off (Setup tab)." : (st.option_indices || []).includes(optIdx) ? "Waiting for index data…" : optIdx + " is switched off in the Setup tab."}</div>`;
    ["#o-flow", "#o-pos", "#o-cmp", "#o-oc", "#o-pnl", "#o-oc-kv"].forEach(id => $(id).innerHTML = ""); return; }
  const nUse = (st.opt_setups || ALL).length, rule = st.opt_min_setups || 1, d = o.chart, chg = o.spot - o.pdc;
  $("#o-name").textContent = o.name;
  $("#o-sub").textContent = `Expiry ${o.expiry} (${o.expiry_kind}) · ${o.dte} days left · lot ${o.lot} · IV ${o.iv}%`;
  $("#o-px").innerHTML = `${fmt(o.spot)}<small class="${cls(chg)}">${sgn(chg, 1)} (${sgn(chg / o.pdc * 100, 2)}%)</small>`;
  let fl = "";
  const steps = (o.flow && o.flow.steps) || [], side = o.flow ? o.flow.side : 1;
  for (let k = 0; k < nUse; k++) {
    if (k) fl += `<span class="arrow"></span>`;
    const s = steps[k];
    if (s) { const isE = k + 1 === rule;
      fl += `<div class="step ${isE ? "entry" : "hit"}"><b>${s.setup} ${side > 0 ? "▲" : "▼"}</b><small>${s.time}</small>${isE ? `<div style="font-size:10.5px;color:var(--up);margin-top:2px">→ PAPER ENTRY next candle</div>` : ""}</div>`; }
    else fl += `<div class="step wait"><b>Setup ${k + 1}</b><small>${k + 1 === rule ? "entry here" : "waiting"}</small></div>`;
  }
  $("#o-flow").innerHTML = (o.flow ? `<span class="meta" style="margin-right:10px;white-space:nowrap">Latest ${side > 0 ? "BUY" : "SELL"} group</span>` : `<span class="meta" style="margin-right:10px">No setups yet today</span>`) + fl;
  const trs = o.trades, lines = [], dotsArr = [], zones = [];
  trs.forEach(t => { const ei = d.t.indexOf(t.entry_time), xi = t.exit_time ? d.t.indexOf(t.exit_time) : null;
    const lbl = t.status === "OPEN";
    lines.push(
      { i: ei, end: xi, v: t.sl_index, col: "#ff4d7d", dash: "5 3", label: lbl ? `SL ${fmt(t.sl_index, 0)}` : "" },
      { i: ei, end: xi, v: t.t1_index, col: "#22d3a6", dash: "5 3", label: lbl ? `T1 ${fmt(t.t1_index, 0)}` : "" },
      { i: ei, end: xi, v: t.t2_index, col: "#22d3a6", dash: "2 3", label: lbl ? `T2 ${fmt(t.t2_index, 0)}` : "" }
    );
    dotsArr.push({ time: t.entry_time, v: t.spot_entry, ring: true, col: "#22d3a6", tag: `${t.strike} ${t.opt_type} @ ${fmt(t.entry_prem, 1)}` });
    (t.legs || "").split(" | ").filter(Boolean).forEach(l => { const [tm, rs] = l.split(" "); const i = d.t.indexOf(tm); if (i >= 0) dotsArr.push({ time: tm, v: d.c[i], col: rs.startsWith("T") ? "#22d3a6" : rs === "SL" ? "#ff4d7d" : "#8b9bbd" }); }); });
  candleSVG($("#o-chart"), d, { h: 310, title: `${o.name} · 5 min`, extra: trs.flatMap(t => [t.sl_index, t.t1_index, t.t2_index]), lines, zones,
    marks: o.signals.map(s => ({ time: s.time, side: s.side, label: s.setup })), dots: dotsArr, slots: 75 });
  const tot = trs.reduce((a, t) => a + t.net_pnl, 0), openN = trs.filter(t => t.status === "OPEN").length;
  $("#o-pos-title").textContent = o.name; $("#o-pos-meta").textContent = `rule ${rule} · ${trs.length} trades · ${openN} open`;
  $("#o-pnl").innerHTML = [["Today P&L", `₹${sgn(tot)}`, cls(tot)], ["Open", openN, ""], ["Closed", trs.length - openN, ""], ["Charges", `₹${fmt(trs.reduce((a, t) => a + t.charges, 0), 0)}`, "dim"]]
    .map(([a, b, c]) => `<div class="pk"><small>${a}</small><b class="${c}">${b}</b></div>`).join("");
  $("#o-pos").innerHTML = trs.map(t => `<tr>
    <td><b>${o.name.split(" ")[0]} ${t.strike} ${t.opt_type}</b>${t.premium_source === "est" ? '<span class="estb" title="Estimated premium (Black-Scholes)">EST</span>' : ""}<small>exp ${t.expiry} · entry ${t.entry_time}</small></td>
    <td><span class="pill ${t.side === "BUY" ? "b" : "s"}">BUY ${t.opt_type}</span> <span style="font:11px var(--mono)">${esc(t.setups)}</span></td>
    <td class="num">${fmt(t.entry_prem)}<small>spot ${fmt(t.spot_entry, 0)}</small></td>
    <td class="num ${cls(t.ltp - t.entry_prem)}">${fmt(t.status === "OPEN" ? t.ltp : t.avg_exit_prem)}<small>${esc(t.legs || "open")}</small></td>
    <td class="num"><span class="down">${fmt(t.sl_prem)}</span> / <span class="up">${fmt(t.t1_prem)}</span> / <span class="up">${fmt(t.t2_prem)}</span><small>${t.t1_hit ? "SL moved to entry" : "≈ at entry"}</small></td>
    <td class="num"><span class="down">${fmt(t.sl_index, 0)}</span> / <span class="up">${fmt(t.t1_index, 0)}</span> / <span class="up">${fmt(t.t2_index, 0)}</span></td>
    <td class="num">${t.qty}<small>${t.lots} lot · risk ₹${fmt(t.risk_amt, 0)}</small></td>
    <td class="num ${cls(t.net_pnl)}"><b>${sgn(t.net_pnl)}</b><small>charges ${fmt(t.charges, 0)}</small></td>
    <td><span class="st ${t.result}">${t.result}</span></td></tr>`).join("");
  const pe = $("#o-pos-empty"); pe.hidden = trs.length > 0;
  const sk = (o.skipped || []).map(x => `${x.time} ${x.side} skipped: ` + (x.why || `1 lot risks ₹${fmt(x.risk_1lot, 0)} > budget ₹${fmt(x.budget, 0)}`));
  pe.textContent = nUse < rule ? `Only ${nUse} setups are enabled but the rule needs ${rule}. No trade can happen.` :
    (o.waiting || []).length ? "Rule met. Entry at the open of the next candle." : `No group of ${rule}/${nUse} setups yet today.`;
  if (sk.length) { pe.hidden = false; pe.textContent = (trs.length ? "" : pe.textContent + " · ") + sk.join(" · "); }
  $("#o-cmp").innerHTML = o.compare.map(c => `<tr class="${c.rule === rule ? "on" : ""}"><td>${c.rule}/${nUse}</td><td class="num">${c.n}</td>
    <td class="num">${c.entries.join(", ") || "—"}</td><td class="num ${cls(c.pnl)}">${c.n ? sgn(c.pnl) : "—"}</td></tr>`).join("");
  const picked = trs.length ? trs[trs.length - 1].strike : null;
  $("#o-oc").innerHTML = o.chain.map(r => `<tr class="${r.atm ? "atm" : ""} ${r.k === picked ? "pick" : ""}"><td class="dim">${r.delta.toFixed(2)}</td><td>${fmt(r.ce)}</td><td class="sk">${r.k}</td><td>${fmt(r.pe)}</td></tr>`).join("");
  $("#o-oc-meta").textContent = `ATM ${o.chain[4].k}`;
  $("#o-oc-kv").innerHTML = `<span>ATM straddle</span><span>${fmt(o.straddle)}</span><span>Expected move to expiry</span><span>± ${fmt(o.straddle, 0)} pts</span><span>Premium source</span><span>${o.premium_source === "api" ? "Alice Blue (real)" : "Estimate (Black-Scholes)"}</span>`;
  $("#o-est").hidden = o.premium_source === "api";
  $("#o-est").textContent = "Premiums are estimated with Black-Scholes (IV from India VIX). Connect Alice Blue in the Setup tab for real premiums. Open interest needs the API too.";
}

// =============== paper desk ===============
function kpi(label, val, sub = "", c = "", extra = "") { return `<div class="kpi"><small>${label}</small><b class="${c}">${val}</b><span>${sub}</span>${extra}</div>`; }
function renderDesk() {
  const p = S.paper || {}, s = p.summary || {}, cfg = S.config || {};
  const opt = Object.entries(S.options || {}).filter(([k]) => !k.startsWith("_")).flatMap(([, o]) => o.trades);
  const optNet = opt.reduce((a, t) => a + t.net_pnl, 0);
  const lossUsed = Math.max(0, -(s.realized || 0)) / (s.limit_loss || 1) * 100;
  const st = SET || {}, sr = st.stock_risk_pct ?? 1, or = st.opt_risk_pct ?? 5, cap = cfg.capital || 100000;
  $("#desk-kpis").innerHTML = kpi("Total P&L today", `₹${sgn((s.net || 0) + optNet)}`, `stocks ₹${sgn(s.net)} · options ₹${sgn(optNet)}`, cls((s.net || 0) + optNet))
    + kpi("Stock trades", `${s.n || 0} / ${cfg.max_trades}`, `${s.open || 0} open · ${s.closed || 0} closed`)
    + kpi("Stock win / loss", `${s.wins || 0} / ${s.losses || 0}`, s.closed ? `${Math.round((s.wins || 0) / s.closed * 100)}% win` : "—")
    + kpi("Option trades", opt.length, `${opt.filter(t => t.status === "OPEN").length} open`)
    + kpi("Risk per trade", `${sr}% · ${or}%`, `stocks ₹${fmt(cap * sr / 100, 0)} · options ₹${fmt(cap * or / 100, 0)}`)
    + kpi("Charges", `₹${fmt((s.charges || 0) + opt.reduce((a, t) => a + t.charges, 0), 0)}`, "brokerage + taxes")
    + kpi("Stock daily loss limit", `${Math.min(100, lossUsed).toFixed(0)}%`, `up to ₹${fmt(s.limit_loss, 0)}`, lossUsed >= 100 ? "down" : "", `<div class="meter"><i style="width:${Math.min(100, lossUsed)}%"></i></div>`);
  const tr = p.trades || [];
  $("#desk-meta").textContent = `${S.header.session || ""} · capital ₹${fmt(cfg.capital, 0)} · ${cfg.risk_pct}% risk per trade`;
  $("#desk-empty").style.display = tr.length ? "none" : "block";
  $("#desk-table tbody").innerHTML = tr.map(t => `<tr>
    <td><b>${esc(t.symbol)}</b><small>${esc(t.sector)}</small></td>
    <td><span class="pill ${t.side === "BUY" ? "b" : "s"}">${t.side}</span> ${esc(t.setups)}<small>signal ${t.signal_time} · entry ${t.entry_time}</small></td>
    <td class="num">${t.score}</td><td class="num">${fmt(t.entry)}</td><td class="num down">${fmt(t.sl)}</td><td class="num up">${fmt(t.t1)} / ${fmt(t.t2)}</td>
    <td class="num">${t.qty}</td><td>${esc(t.exit_reason)}<small>${esc(t.legs || "")}</small></td><td class="num dim">${fmt(t.charges, 0)}</td>
    <td class="num ${cls(t.net_pnl)}">${sgn(t.net_pnl)}</td><td class="num ${cls(t.r_multiple)}">${sgn(t.r_multiple, 2)}</td><td><span class="st ${t.result}">${t.result}</span></td></tr>`).join("");
  $("#desk-opt-empty").style.display = opt.length ? "none" : "block";
  $("#desk-opt tbody").innerHTML = opt.map(t => `<tr><td><b>${t.index} ${t.strike} ${t.opt_type}</b>${t.premium_source === "est" ? '<span class="estb">EST</span>' : ""}<small>exp ${t.expiry}</small></td>
    <td><span class="pill ${t.side === "BUY" ? "b" : "s"}">BUY ${t.opt_type}</span> ${esc(t.setups)}<small>signal ${t.signal_time} · entry ${t.entry_time}</small></td>
    <td class="num">${fmt(t.entry_prem)}</td><td class="num ${cls((t.status === "OPEN" ? t.ltp : t.avg_exit_prem) - t.entry_prem)}">${fmt(t.status === "OPEN" ? t.ltp : t.avg_exit_prem)}</td>
    <td class="num"><span class="down">${fmt(t.sl_prem)}</span> / <span class="up">${fmt(t.t1_prem)}</span> / <span class="up">${fmt(t.t2_prem)}</span><small>${t.t1_hit ? "SL moved to entry" : "≈ at entry"}</small></td>
    <td class="num"><span class="down">${fmt(t.sl_index, 0)}</span> / <span class="up">${fmt(t.t1_index, 0)}</span> / <span class="up">${fmt(t.t2_index, 0)}</span></td>
    <td class="num">${t.qty}</td><td>${esc(t.exit_reason)}<small>${esc(t.legs || "")}</small></td><td class="num dim">${fmt(t.charges, 0)}</td>
    <td class="num ${cls(t.net_pnl)}">${sgn(t.net_pnl)}</td><td><span class="st ${t.result}">${t.result}</span></td></tr>`).join("");
  const stS = st.stock_setups || ALL, opS = st.opt_setups || ALL;
  $("#rules").innerHTML = [
    `Stocks entry rule: <b>${st.stock_min_setups || 1}/${stS.length}</b> of [${stS.join(", ")}] agree (same direction, within 60 min)`,
    `Options entry rule: <b>${st.opt_min_setups || 1}/${opS.length}</b> of [${opS.join(", ")}] agree (same direction, within 60 min)`,
    `Stocks: call score <b>${st.stock_min_score ?? cfg.paper_min}+</b> and Risk Guard <b>PASS</b>`,
    `Entry at the <b>open</b> of the candle after the signal`,
    `Stock qty: <b>${cfg.risk_pct}%</b> of capital at risk ÷ (entry − SL), within capital × 5 (MIS)`,
    `<b>T1 (${cfg.t1_r}R)</b>: half out, stop moves to entry. Rest at <b>T2 (${cfg.t2_r}R)</b>`,
    `SL and T1 in the same candle counts as <b>SL</b> (conservative)`,
    `Everything closed at <b>${cfg.square_off}</b>`,
    `Stocks: max <b>${cfg.max_trades}</b> trades/day, <b>${cfg.max_open}</b> open at once, stop after <b>${cfg.daily_loss_pct}%</b> daily loss`,
    `Options: BUY CE / BUY PE, ${["1 OTM", "ATM", "1 ITM"][(st.strike_shift ?? 0) + 1]}, <b>${st.opt_risk_pct ?? 5}%</b> risk (max ${st.opt_max_lots ?? 10} lots), exits on index levels, max <b>${st.opt_max_trades}</b>/index/day`,
    `All charges deducted: brokerage, STT, exchange, SEBI, stamp duty, GST`].map(x => `<li>${x}</li>`).join("");
  loadHistory();
}

// =============== trade history (Paper Desk) ===============
let histAt = 0;
async function loadHistory(force) {
  if (!$("#view-desk").classList.contains("active")) return;
  const key = `${H.book}|${H.mode}`;
  if (!force && H.data && H.key === key && Date.now() - histAt < 120000) return;
  try { H.data = await (await fetch(`/api/report?mode=${H.mode}${H.book === "options" ? "&book=options" : ""}`)).json(); H.key = key; histAt = Date.now(); } catch { return; }
  renderHistory();
}
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const dshort = d => d ? `${+d.slice(8, 10)} ${MON[+d.slice(5, 7) - 1]}` : "";
const dlong = d => { const x = new Date(d + "T00:00"); return `${["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"][x.getDay()]}, ${x.getDate()} ${MON[x.getMonth()]} ${x.getFullYear()}`; };
function renderHistory() {
  const r = H.data; if (!r) return;
  const isOpt = r.book === "options";
  let trades = (r.trades || []).slice();
  const dates = [...new Set(trades.map(t => t.date))].sort().reverse();
  const keep = H.range ? new Set(dates.slice(0, H.range)) : new Set(dates);
  trades = trades.filter(t => keep.has(t.date));
  const net = trades.reduce((a, t) => a + (+t.net_pnl || 0), 0), wins = trades.filter(t => +t.net_pnl > 0).length;
  const byDay = {}; trades.forEach(t => (byDay[t.date] = byDay[t.date] || []).push(t));
  const dayNets = Object.values(byDay).map(a => a.reduce((x, t) => x + (+t.net_pnl || 0), 0));
  const worst = trades.length ? Math.min(...trades.map(t => +t.net_pnl || 0)) : 0;
  const ls = H.mode === "backtest" ? (SETS.backtest || SET || {}) : (SET || {});
  $("#h-kpis").innerHTML = kpi("Net P&L", `₹${sgn(net)}`, (() => { const k = Object.keys(byDay).sort(); return k.length ? `${k.length} day${k.length > 1 ? "s" : ""} · ${dshort(k[0])}${k.length > 1 ? " – " + dshort(k[k.length - 1]) : ""}` : "—"; })(), cls(net))
    + kpi("Trades", trades.length, isOpt ? `options rule ${ls.opt_min_setups}/${(ls.opt_setups || ALL).length}` : `stock rule ${ls.stock_min_setups}/${(ls.stock_setups || ALL).length}`)
    + kpi("Win rate", trades.length ? `${Math.round(wins / trades.length * 100)}%` : "—", `${wins} won · ${trades.length - wins} lost/BE`, wins / (trades.length || 1) >= .5 ? "up" : "")
    + kpi("Green days", `${dayNets.filter(x => x > 0).length} / ${dayNets.length}`, dayNets.length ? `best ₹${sgn(Math.max(...dayNets))} · worst ₹${sgn(Math.min(...dayNets))}` : "—")
    + kpi("Biggest loss", worst < 0 ? `₹${sgn(worst)}` : "—", "single trade", worst < 0 ? "down" : "");
  $("#h-empty").hidden = trades.length > 0;
  if (!trades.length) { $("#h-table").innerHTML = ""; $("#h-empty").textContent = H.mode === "live" ? "No closed live paper trades yet. Live trades are saved at the end of each market day." : "No backtest trades yet."; return; }
  const cols = isOpt ? 8 : 8;
  let body = "";
  Object.keys(byDay).sort().reverse().forEach(d => {
    const arr = byDay[d], dnet = arr.reduce((x, t) => x + (+t.net_pnl || 0), 0), dw = arr.filter(t => +t.net_pnl > 0).length;
    body += `<tr class="dayrow"><td colspan="${cols - 2}"><span class="dchip">📅 ${dlong(d)}</span> · ${arr.length} trades · ${dw} won</td><td class="num ${cls(dnet)}"><b>₹${sgn(dnet)}</b></td><td></td></tr>`;
    body += arr.map(t => isOpt
      ? `<tr><td class="dt"><b>${dshort(t.date)}</b> ${t.entry_time}<small>→ ${t.exit_time || "—"}</small></td><td><b>${t.index} ${t.strike} ${t.opt_type}</b>${t.premium_source === "est" ? '<span class="estb">EST</span>' : ""}</td><td><span class="pill ${t.side === "BUY" ? "b" : "s"}">${t.side}</span> ${esc(t.setups)}</td><td class="num">${fmt(t.entry_prem)}</td><td class="num">${t.qty}</td><td>${esc(t.exit_reason)}<small>${esc(t.legs)}</small></td><td class="num ${cls(t.net_pnl)}">${sgn(t.net_pnl)}</td><td class="num ${cls(t.r_multiple)}">${sgn(t.r_multiple, 2)}</td></tr>`
      : `<tr><td class="dt"><b>${dshort(t.date)}</b> ${t.entry_time}<small>→ ${t.exit_time || "—"}</small></td><td><b>${esc(t.symbol)}</b><small>${esc(t.sector)}</small></td><td><span class="pill ${t.side === "BUY" ? "b" : "s"}">${t.side}</span> ${esc(t.setups)}</td><td class="num">${fmt(t.entry)}</td><td class="num down">${fmt(t.sl)}</td><td class="num">${t.qty}</td><td>${esc(t.exit_reason)}<small>${esc(t.legs)}</small></td><td class="num ${cls(t.net_pnl)}">${sgn(t.net_pnl)}</td><td class="num ${cls(t.r_multiple)}">${sgn(t.r_multiple, 2)}</td></tr>`).join("");
  });
  $("#h-table").innerHTML = (isOpt
    ? `<thead><tr><th>DATE · TIME</th><th>CONTRACT</th><th>CALL</th><th class="num">ENTRY PREM</th><th class="num">QTY</th><th>EXIT</th><th class="num">NET ₹</th><th class="num">R</th></tr></thead>`
    : `<thead><tr><th>DATE · TIME</th><th>STOCK</th><th>CALL</th><th class="num">ENTRY</th><th class="num">SL</th><th class="num">QTY</th><th>EXIT</th><th class="num">NET ₹</th><th class="num">R</th></tr></thead>`) + `<tbody>${body}</tbody>`;
}

// =============== P&L Calendar ===============
const CAL = { book: store.get("c.book", "all"), mode: store.get("c.mode", "live"), show: store.get("c.show", "pnl"),
  wkend: store.get("c.wkend", false), ym: null, sel: null, data: null, key: "" };
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const WDAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"];

function initCal() {
  [["#c-book", "book"], ["#c-mode", "mode"], ["#c-show", "show"]].forEach(([id, k]) => $$(id + " button").forEach(b => {
    b.classList.toggle("on", CAL[k] === b.dataset.v);
    b.onclick = () => { CAL[k] = b.dataset.v; store.set("c." + k, CAL[k]); $$(id + " button").forEach(x => x.classList.toggle("on", x === b));
      if (k === "show") renderCal(); else loadCal(true); };
  }));
  $("#c-wkend").checked = CAL.wkend;
  $("#c-wkend").onchange = e => { CAL.wkend = e.target.checked; store.set("c.wkend", CAL.wkend); renderCal(); };
  $("#c-prev").onclick = () => { if (!CAL.ym) return; let [y, m] = CAL.ym; m--; if (m < 0) { m = 11; y--; } CAL.ym = [y, m]; CAL.sel = null; renderCal(); };
  $("#c-next").onclick = () => { if (!CAL.ym) return; let [y, m] = CAL.ym; m++; if (m > 11) { m = 0; y++; } CAL.ym = [y, m]; CAL.sel = null; renderCal(); };
  $("#c-today").onclick = () => {
    const ref = (S && S.header && S.header.session) || new Date().toISOString().slice(0, 10);
    const [y, m] = ref.split("-").map(Number);
    CAL.ym = [y, m - 1]; CAL.sel = ref; renderCal();
  };
  $("#c-dl").onclick = downloadCalCSV;
}

async function loadCal(force) {
  if (!$("#view-cal").classList.contains("active")) return;
  const key = `${CAL.book}|${CAL.mode}`;
  if (!force && CAL.data && CAL.key === key) { renderCal(); return; }
  try {
    let rows = [];
    if (CAL.book === "all" || CAL.book === "paper") {
      const r1 = await (await fetch(`/api/report?mode=${CAL.mode}`)).json();
      rows = rows.concat((r1.trades || []).map(t => ({ ...t, _book: "STK" })));
    }
    if (CAL.book === "all" || CAL.book === "options") {
      const r2 = await (await fetch(`/api/report?mode=${CAL.mode}&book=options`)).json();
      rows = rows.concat((r2.trades || []).map(t => ({ ...t, _book: "OPT" })));
    }
    CAL.data = rows; CAL.key = key;
    if (!CAL.ym) {
      const latest = rows.map(t => t.date).sort().pop() || (S && S.header && S.header.session) || new Date().toISOString().slice(0, 10);
      const [y, m] = latest.split("-").map(Number);
      CAL.ym = [y, m - 1];
    }
    renderCal();
  } catch { }
}

function renderCal() {
  if (!CAL.ym) return;
  const [y, m] = CAL.ym;
  const prefix = `${y}-${String(m + 1).padStart(2, "0")}`;
  $("#c-title").textContent = `${MONTHS[m]} ${y}`;
  const mTrades = (CAL.data || []).filter(t => (t.date || "").startsWith(prefix));
  const byDay = {};
  mTrades.forEach(t => (byDay[t.date] = byDay[t.date] || []).push(t));

  const net = mTrades.reduce((a, t) => a + (+t.net_pnl || 0), 0);
  const wins = mTrades.filter(t => +t.net_pnl > 0).length;
  const chg = mTrades.reduce((a, t) => a + (+t.charges || 0), 0);
  const dList = Object.entries(byDay).map(([d, arr]) => ({ d, pnl: arr.reduce((a, t) => a + (+t.net_pnl || 0), 0) }));
  const gDays = dList.filter(x => x.pnl > 0).length, rDays = dList.filter(x => x.pnl < 0).length;
  const best = dList.length ? dList.reduce((a, b) => b.pnl > a.pnl ? b : a) : null;
  const worst = dList.length ? dList.reduce((a, b) => b.pnl < a.pnl ? b : a) : null;

  $("#c-sum").innerHTML = [
    ["MONTH", MONTHS[m], `${CAL.mode === "live" ? "live paper" : "backtest"}`],
    ["MONTHLY P&L", `<span class="${cls(net)}">₹${sgn(net)}</span>`, `${CAL.book === "all" ? "stocks + options" : CAL.book}`],
    ["TRADES", mTrades.length, `${dList.length} trading days`],
    ["WIN RATE", mTrades.length ? `${(wins / mTrades.length * 100).toFixed(1)}%` : "—", `${wins} won · ${mTrades.length - wins} lost/BE`, wins / (mTrades.length || 1) >= .5 ? "up" : ""],
    ["GREEN / RED DAYS", `<span class="up">${gDays}</span> / <span class="down">${rDays}</span>`, "this month"],
    ["BEST DAY", best ? `<span class="${cls(best.pnl)}">₹${sgn(best.pnl)}</span>` : "—", best ? dshort(best.d) : "—"],
    ["WORST DAY", worst && worst.pnl < 0 ? `<span class="down">₹${sgn(worst.pnl)}</span>` : "—", worst && worst.pnl < 0 ? dshort(worst.d) : "—"],
    ["CHARGES", `₹${fmt(chg, 0)}`, "brokerage + taxes"],
  ].map(([a, b, c, cl]) => `<div class="cs"><small>${a}</small><b class="${cl || ""}">${b}</b><span>${c}</span></div>`).join("");

  const cols = CAL.wkend ? 7 : 5;
  $("#c-head").style.gridTemplateColumns = `repeat(${cols}, 1fr)`;
  $("#c-grid").style.gridTemplateColumns = `repeat(${cols}, 1fr)`;
  $("#c-head").innerHTML = WDAYS.slice(0, cols).map(d => `<div>${d}</div>`).join("");

  const first = new Date(y, m, 1), last = new Date(y, m + 1, 0);
  const startMon = new Date(first); startMon.setDate(first.getDate() - ((first.getDay() + 6) % 7));
  const endSun = new Date(last); endSun.setDate(last.getDate() + (6 - (last.getDay() + 6) % 7));
  const maxAbs = Math.max(1, ...dList.map(x => Math.abs(x.pnl)));
  const todayIso = (S && S.header && S.header.session) || new Date().toISOString().slice(0, 10);

  let html = "";
  for (let cur = new Date(startMon); cur <= endSun; cur.setDate(cur.getDate() + 1)) {
    const wd = (cur.getDay() + 6) % 7;
    if (!CAL.wkend && wd >= 5) continue;
    const iso = `${cur.getFullYear()}-${String(cur.getMonth() + 1).padStart(2, "0")}-${String(cur.getDate()).padStart(2, "0")}`;
    const inM = cur.getMonth() === m;
    const arr = byDay[iso] || [];
    const dpnl = arr.reduce((a, t) => a + (+t.net_pnl || 0), 0);
    const inten = arr.length ? Math.min(1, Math.abs(dpnl) / maxAbs).toFixed(2) : 0;
    const clsList = ["cd", inM ? "" : "out", arr.length ? "has" : "", arr.length ? (dpnl >= 0 ? "win" : "loss") : "", iso === todayIso ? "today" : "", iso === CAL.sel ? "sel" : ""].filter(Boolean).join(" ");
    html += `<div class="${clsList}" data-d="${iso}" style="--i:${inten}">
      <div class="topr"><span>${cur.getDate()}</span>${iso === todayIso ? '<span class="td">TODAY</span>' : `<small>${WDAYS[wd]}</small>`}</div>
      ${arr.length ? (CAL.show === "pnl"
        ? `<div class="val ${cls(dpnl)}">${dpnl >= 0 ? "+" : "−"}₹${fmt(Math.abs(dpnl), 0)}</div><div class="sub">∿ ${arr.length} trade${arr.length > 1 ? "s" : ""}</div>`
        : `<div class="val cy">${arr.length} trade${arr.length > 1 ? "s" : ""}</div><div class="sub ${cls(dpnl)}">${dpnl >= 0 ? "+" : "−"}₹${fmt(Math.abs(dpnl), 0)}</div>`)
        : `<div></div><div></div>`}
    </div>`;
  }
  $("#c-grid").innerHTML = html;
  $("#c-grid").onclick = e => {
    const el = e.target.closest(".cd.has"); if (!el) return;
    CAL.sel = el.dataset.d; renderCal(); showCalDay(CAL.sel, byDay[CAL.sel] || []);
  };
  if (CAL.sel && byDay[CAL.sel]) showCalDay(CAL.sel, byDay[CAL.sel]);
  else $("#c-day").hidden = true;
}

function showCalDay(iso, arr) {
  $("#c-day").hidden = false;
  const dnet = arr.reduce((a, t) => a + (+t.net_pnl || 0), 0);
  $("#c-day-t").textContent = `📅 ${dlong(iso)}`;
  $("#c-day-m").innerHTML = `${arr.length} trades · <b class="${cls(dnet)}">₹${sgn(dnet)}</b>`;
  $("#c-day-table").innerHTML = `<thead><tr><th>TIME</th><th>INSTRUMENT</th><th>CALL</th><th class="num">ENTRY</th><th class="num">QTY</th><th>EXIT</th><th class="num">CHARGES</th><th class="num">NET ₹</th><th class="num">R</th></tr></thead><tbody>` +
    arr.map(t => {
      const isOpt = t._book === "OPT" || t.opt_type;
      const name = isOpt ? `${t.index} ${t.strike} ${t.opt_type}` : t.symbol;
      return `<tr><td>${t.entry_time}<small>→ ${t.exit_time || "—"}</small></td><td><b>${esc(name)}</b><small>${isOpt ? "Option" : esc(t.sector || "Stock")}</small></td>
        <td><span class="pill ${t.side === "BUY" ? "b" : "s"}">${t.side}</span> ${esc(t.setups)}</td>
        <td class="num">${fmt(isOpt ? t.entry_prem : t.entry)}</td><td class="num">${t.qty}</td>
        <td>${esc(t.exit_reason)}<small>${esc(t.legs)}</small></td><td class="num dim">${fmt(t.charges, 0)}</td>
        <td class="num ${cls(t.net_pnl)}">${sgn(t.net_pnl)}</td><td class="num ${cls(t.r_multiple)}">${sgn(t.r_multiple, 2)}</td></tr>`;
    }).join("") + "</tbody>";
}

function downloadCalCSV() {
  if (!CAL.ym || !CAL.data) return;
  const [y, m] = CAL.ym, prefix = `${y}-${String(m + 1).padStart(2, "0")}`;
  const rows = CAL.data.filter(t => (t.date || "").startsWith(prefix));
  if (!rows.length) return;
  const cols = ["date", "_book", "symbol", "index", "strike", "opt_type", "side", "setups", "entry_time", "exit_time", "entry", "entry_prem", "qty", "exit_reason", "charges", "net_pnl", "r_multiple"];
  const csv = [cols.join(","), ...rows.map(r => cols.map(c => `"${String(r[c] ?? "").replace(/"/g, '""')}"`).join(","))].join("\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  a.download = `trade_nse_calendar_${prefix}_${CAL.mode}.csv`;
  a.click();
}

// =============== performance lab ===============
async function loadLab() {
  $("#lab-csv").href = `/api/journal.csv?mode=${labMode}${labBook === "options" ? "&book=options" : ""}`;
  const f = $("#lab-from").value, t = $("#lab-to").value;
  const rng = `${f ? "&from=" + encodeURIComponent(f) : ""}${t ? "&to=" + encodeURIComponent(t) : ""}`;
  try { LAB = await (await fetch(`/api/report?mode=${labMode}${labBook === "options" ? "&book=options" : ""}${rng}`)).json(); } catch { return; }
  renderLab();
}
function renderLab() {
  const r = LAB, s = r.summary || {}, bf = (S && S.backfill) || {}, isOpt = r.book === "options";
  $("#lab-bf").textContent = bf.status === "running" ? `Backtest running: ${bf.done}/${bf.total} days` : bf.status === "download" ? "Loading 60-day data…" : bf.status === "error" ? `⚠ ${bf.msg}` : (bf.msg || "");
  $("#calls-box").hidden = isOpt; $("#blocked-box").hidden = isOpt; $("#lab-compare-box").hidden = !isOpt;
  if (isOpt) renderCompare(r.compare, s.rule);
  if (!s.n) { $("#lab-kpis").innerHTML = `<div class="kpi"><small>Journal</small><b>—</b><span>${labMode === "live" ? "No live paper trades yet" : "Backtest is running, trades will appear shortly"}</span></div>`;
    ["#eq-chart", "#dd-chart", "#daily-chart", "#lab-by", "#calls-an", "#blocked"].forEach(id => $(id).innerHTML = ""); $("#lab-table").innerHTML = ""; return; }
  $("#lab-kpis").innerHTML = kpi("Net P&L", `₹${sgn(s.net)}`, isOpt ? `rule ${s.rule} · ${s.est_share}% estimated premiums` : `${sgn(s.ret_pct, 1)}% on capital`, cls(s.net))
    + kpi("Trades", s.n, `${s.days} days · ${s.green_days} green`)
    + kpi("Win rate", `${s.win_pct}%`, `avg win ₹${fmt(s.avg_win, 0)} · loss ₹${fmt(Math.abs(s.avg_loss), 0)}`, s.win_pct >= 50 ? "up" : "")
    + kpi("Profit factor", s.pf ?? "—", "gross win ÷ gross loss", (s.pf || 0) >= 1 ? "up" : "down")
    + kpi("Avg R / trade", sgn(s.avg_r, 2), `total ${sgn(s.total_r, 1)}R`, cls(s.avg_r))
    + kpi("Max drawdown", `₹${sgn(s.max_dd)}`, isOpt ? "peak to trough" : `${s.max_loss_streak} losses in a row max`, "down")
    + kpi("Charges", `₹${fmt(s.charges, 0)}`, isOpt ? "STT 0.15% on premium sold" : `avg hold ${s.avg_hold} min`);
  $("#eq-meta").textContent = `${r.curve.length} trades`;
  lineChart($("#eq-chart"), r.curve.map(p => p.eq), r.curve.map(p => `${p.d} · ${p.id.split("-").slice(3).join("-")}`), { h: 210, color: "#38bdf8", area: true, zero: true });
  lineChart($("#dd-chart"), r.curve.map(p => p.dd), r.curve.map(p => p.d), { h: 80, color: "#ff4d7d", area: true, label: "Drawdown" });
  const dp = r.daily; $("#daily-meta").textContent = `${dp.filter(x => x.pnl > 0).length} green / ${dp.filter(x => x.pnl < 0).length} red days`;
  barChart($("#daily-chart"), dp.map(x => x.pnl), dp.map(x => x.d));
  if (!isOpt) {
    const bmax = Math.max(1, ...r.blocked.map(b => b.n));
    $("#blocked").innerHTML = r.blocked.map(b => `<div class="blk"><span>${esc(b.k)}</span><span class="bar"><i style="width:${b.n / bmax * 100}%"></i></span><span class="num">${b.n}</span></div>`).join("") || `<span class="meta">—</span>`;
    const ca = r.calls;
    $("#calls-an").innerHTML = ["Confluence", "Score", "Conflict"].map(k => `<div><h4 style="margin:0 0 6px;font-size:11px;letter-spacing:1.5px;color:var(--faint)">${k.toUpperCase()}</h4>
      <table class="bdt"><tr><th>${k}</th><th>Calls</th><th>T1 %</th><th>Avg R</th><th></th></tr>${(ca[k] || []).map(x => `<tr><td>${esc(x.k)}</td><td>${x.n}</td>
        <td>${x.t1_pct}%</td><td class="${cls(x.avg_r)}">${sgn(x.avg_r, 2)}</td><td>${rbar(x.avg_r, 1.5)}</td></tr>`).join("")}</table></div>`).join("");
  }
  $("#lab-by").innerHTML = Object.entries(r.by).map(([k, rows]) => `<div class="glass bd"><h4>${k}</h4><table class="bdt">
    <tr><th>${k}</th><th>n</th><th>Win%</th><th>Avg R</th><th>Net ₹</th><th></th></tr>${rows.map(x => `<tr><td>${esc(x.k)}</td><td>${x.n}</td>
      <td class="${x.win_pct >= 50 ? "up" : "down"}">${x.win_pct}</td><td class="${cls(x.avg_r)}">${sgn(x.avg_r, 2)}</td><td class="${cls(x.net)}">${sgn(x.net)}</td><td>${rbar(x.avg_r, 1.5)}</td></tr>`).join("")}</table></div>`).join("");
  renderLabTable();
}
function renderCompare(rows, sel) {
  const ix = ["NIFTY", "BANKNIFTY", "Both"];
  $("#lab-compare").innerHTML = `<thead><tr><th>Index</th>${[1, 2, 3, 4].map(r => `<th class="num">Rule ${r}${r === sel ? " ◂" : ""}</th>`).join("")}</tr></thead><tbody>` +
    ix.map(name => `<tr><td><b>${name}</b><small>trades · win% · net ₹ · avg R</small></td>${[1, 2, 3, 4].map(r => { const x = rows.find(z => z.index === name && z.rule === r) || {};
      return `<td class="num" style="${r === sel ? "background:var(--cyan-bg)" : ""}">${x.n ? `${x.n} · ${x.win_pct}%<br><b class="${cls(x.net)}">${sgn(x.net)}</b> <span class="${cls(x.avg_r)}">${sgn(x.avg_r, 2)}R</span>` : "—"}</td>`; }).join("")}</tr>`).join("") + "</tbody>";
}
function rbar(v, max) { const w = Math.min(1, Math.abs(v || 0) / max) * 45;
  return `<span class="rbar"><i style="${v >= 0 ? `left:50%;width:${w}px;background:var(--up)` : `right:50%;width:${w}px;background:var(--down)`}"></i></span>`; }
function renderLabTable() {
  if (!LAB || !LAB.trades) return; const q = $("#lab-search").value.trim().toUpperCase(), isOpt = LAB.book === "options";
  const rows = LAB.trades.filter(t => !q || (t.symbol || t.index || "").includes(q) || (t.setups || "").includes(q) || (t.date || "").includes(q));
  $("#lab-count").textContent = `${rows.length} trades`;
  if (isOpt) {
    $("#lab-table").innerHTML = `<thead><tr><th>Date</th><th>Contract</th><th>Call</th><th class="num">Entry prem</th><th class="num">Qty</th><th>Exit</th><th class="num">Net ₹</th><th class="num">R</th><th class="num">Prem %</th></tr></thead><tbody>` +
      rows.slice(0, 400).map(t => `<tr><td>${t.date}<small>${t.entry_time} → ${t.exit_time || "—"}</small></td><td><b>${t.index} ${t.strike} ${t.opt_type}</b>${t.premium_source === "est" ? '<span class="estb">EST</span>' : ""}<small>exp ${t.expiry}</small></td>
        <td><span class="pill ${t.side === "BUY" ? "b" : "s"}">${t.side}</span> ${esc(t.setups)}</td><td class="num">${fmt(t.entry_prem)}</td><td class="num">${t.qty}</td>
        <td>${esc(t.exit_reason)}<small>${esc(t.legs)}</small></td><td class="num ${cls(t.net_pnl)}">${sgn(t.net_pnl)}</td><td class="num ${cls(t.r_multiple)}">${sgn(t.r_multiple, 2)}</td><td class="num ${cls(t.prem_ret_pct)}">${sgn(t.prem_ret_pct, 1)}%</td></tr>`).join("") + "</tbody>";
    return;
  }
  $("#lab-table").innerHTML = `<thead><tr><th>Date</th><th>Stock</th><th>Call</th><th class="num">Score</th><th class="num">Entry</th><th class="num">SL</th><th>Exit</th><th class="num">MC T1</th><th class="num">Net ₹</th><th class="num">R</th><th class="num">MFE / MAE</th></tr></thead><tbody>` +
    rows.slice(0, 400).map(t => `<tr><td>${t.date}<small>${t.entry_time} → ${t.exit_time || "—"}</small></td><td><b>${esc(t.symbol)}</b><small>${esc(t.sector)}</small></td>
    <td><span class="pill ${t.side === "BUY" ? "b" : "s"}">${t.side}</span> ${esc(t.setups)}</td><td class="num">${t.score}</td>
    <td class="num">${fmt(t.entry)}</td><td class="num down">${fmt(t.sl)}</td><td>${esc(t.exit_reason)}<small>${esc(t.legs)}</small></td>
    <td class="num">${t.mc_t1 == null || t.mc_t1 === "" ? "—" : t.mc_t1 + "%"}</td><td class="num ${cls(t.net_pnl)}">${sgn(t.net_pnl)}</td>
    <td class="num ${cls(t.r_multiple)}">${sgn(t.r_multiple, 2)}</td><td class="num dim">${fmt(t.mfe_r, 1)} / ${fmt(t.mae_r, 1)}</td></tr>`).join("") + "</tbody>";
}

// -------- charts (SVG with hover) --------
function lineChart(el, vals, labels, o) {
  const W = Math.max(300, el.clientWidth - 20), H = o.h, PL = 62, PR = 10, PT = 10, PB = 16;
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
  const svg = $("svg", el), xh = $(".xh", svg), dot = $(".dot", svg);
  svg.onmousemove = e => { const rc = svg.getBoundingClientRect(), px = (e.clientX - rc.left) / rc.width * W;
    const i = Math.max(0, Math.min(vals.length - 1, Math.round((px - PL) / (W - PL - PR) * (vals.length - 1))));
    xh.setAttribute("x1", x(i)); xh.setAttribute("x2", x(i)); xh.setAttribute("visibility", "visible");
    dot.setAttribute("cx", x(i)); dot.setAttribute("cy", y(vals[i])); dot.setAttribute("visibility", "visible");
    showTip(e, `${esc(labels[i])}<br><b class="${cls(vals[i])}">₹${sgn(vals[i])}</b>`); };
  svg.onmouseleave = () => { xh.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); hideTip(); };
}
function barChart(el, vals, labels) {
  const W = Math.max(300, el.clientWidth - 20), H = 200, PL = 62, PR = 10, PT = 10, PB = 18;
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
  $("svg", el).onmousemove = e => { const i = e.target.dataset.i; if (i == null) { hideTip(); return; } showTip(e, `${labels[i]}<br><b class="${cls(vals[i])}">₹${sgn(vals[i])}</b>`); };
  $("svg", el).onmouseleave = hideTip;
}

// =============== pre-market / alerts ===============
function renderPre() {
  $("#pre-table tbody").innerHTML = (S.premarket || []).map(x => `<tr><td><b>${esc(x.symbol)}</b></td><td class="dim">${esc(x.sector)}</td>
    <td class="num">${fmt(x.pdc)}</td><td class="num">${fmt(x.pdh)}</td><td class="num">${fmt(x.pdl)}</td><td class="num">${fmt(x.open)}</td>
    <td class="num ${cls(x.gap)}">${pct(x.gap)}</td><td class="num ${cls(x.chg)}">${pct(x.chg)}</td><td>${x.tags.map(t => `<span class="tag">${esc(t.replace("javal", "near"))}</span>`).join("")}</td><td class="num">${fmt(x.wscore, 0)}</td></tr>`).join("");
}
// =============== alerts, sounds & voice ===============
const VOICES = () => ("speechSynthesis" in window ? speechSynthesis.getVoices() : []).filter(v => /^(en|hi)/i.test(v.lang));
function fillVoices() {
  const el = $("#a-voice"); if (!el) return;
  const vs = VOICES();
  el.hidden = !(AL.sound === "voice" || AL.sound === "both") || !vs.length;
  el.innerHTML = vs.map(v => `<option value="${esc(v.name)}">${esc(v.name)} (${v.lang})</option>`).join("");
  if (AL.voice && vs.some(v => v.name === AL.voice)) el.value = AL.voice;
  else if (vs.length) { const pref = vs.find(v => /en-IN|hi-IN/i.test(v.lang)) || vs[0]; AL.voice = pref.name; el.value = AL.voice; }
}
function initAlerts() {
  $("#a-sound").value = AL.sound; $("#a-what").value = AL.what;
  $("#a-sound").onchange = e => { AL.sound = e.target.value; store.set("a.sound", AL.sound); fillVoices(); };
  $("#a-voice").onchange = e => { AL.voice = e.target.value; store.set("a.voice", AL.voice); };
  $("#a-what").onchange = e => { AL.what = e.target.value; store.set("a.what", AL.what); };
  if ("speechSynthesis" in window) { fillVoices(); speechSynthesis.onvoiceschanged = fillVoices; }
  $("#a-test").onclick = () => { const m = AL.sound === "off" ? "chime" : AL.sound;
    playAlerts([{ kind: "OPTION", text: "test", v: { type: "option", sym: "NIFTY", strike: 25000, opt: "CE", status: "OPEN", exit: "OPEN", pnl: 0 } }], m);
    setTimeout(() => playAlerts([{ kind: "OPTION", text: "test", v: { type: "option", sym: "NIFTY", strike: 25000, opt: "CE", status: "CLOSED", exit: "T1+T2", pnl: 4200 } }], m), 3500);
    setTimeout(() => playAlerts([{ kind: "PAPER", text: "test", v: { type: "stock", sym: "RELIANCE", side: "BUY", status: "CLOSED", exit: "SL", pnl: -1000 } }], m), 7500); };
}
function mood(a) {
  const v = a.v || {};
  if (v.status === "CLOSED") return (v.pnl || 0) >= 0 ? "win" : "loss";
  if (a.kind === "PAPER" || a.kind === "OPTION") return "entry";
  return "call";
}
function playSound(kind, style) {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const seqs = {
      beep: { call: [[880, .14]], entry: [[988, .12], [1175, .14]], win: [[1047, .12], [1319, .18]], loss: [[440, .16], [349, .22]] },
      chime: { call: [[659, .1], [880, .16]], entry: [[587, .1], [880, .1], [1175, .18]], win: [[523, .1], [659, .1], [784, .12], [1047, .22]], loss: [[494, .14], [392, .16], [311, .26]] },
      bell: { call: [[1047, .25]], entry: [[1175, .2], [1568, .28]], win: [[1319, .18], [1568, .2], [2093, .3]], loss: [[392, .25], [294, .35]] },
    };
    const notes = (seqs[style] || seqs.chime)[kind] || [[880, .14]];
    let t = ctx.currentTime;
    notes.forEach(([f, dur]) => {
      const o = ctx.createOscillator(), g = ctx.createGain();
      o.type = style === "bell" ? "triangle" : "sine"; o.frequency.value = f;
      g.gain.setValueAtTime(.09, t); g.gain.exponentialRampToValueAtTime(.001, t + dur);
      o.connect(g); g.connect(ctx.destination); o.start(t); o.stop(t + dur); t += dur * 0.85;
    });
    return Math.round(notes.reduce((a, x) => a + x[1] * 850, 0));
  } catch { return 0; }
}
function sayText(a, lang = "en") {
  const v = a.v || {}; const hi = /^hi/i.test(lang);
  if (v.type === "option") {
    const c = `${v.sym} ${v.strike} ${v.opt === "CE" ? "call" : "put"}`;
    if (v.status === "OPEN") return hi ? `पेपर ट्रेड। ${c} खरीदा।` : `Paper trade. Bought ${c}.`;
    const p = Math.round(Math.abs(v.pnl || 0));
    return hi ? `${c} बंद। ${v.exit}। ${p} रुपये ${(v.pnl || 0) >= 0 ? "मुनाफा" : "नुकसान"}।` : `${c} closed. ${v.exit}. ${p} rupees ${(v.pnl || 0) >= 0 ? "profit" : "loss"}.`;
  }
  if (v.type === "stock") {
    if (v.status === "OPEN") return hi ? `पेपर ट्रेड। ${v.sym} ${v.side === "BUY" ? "खरीदा" : "बेचा"}।` : `Paper trade. ${v.side === "BUY" ? "Bought" : "Sold"} ${v.sym}.`;
    const p = Math.round(Math.abs(v.pnl || 0));
    return hi ? `${v.sym} बंद। ${v.exit}। ${p} रुपये ${(v.pnl || 0) >= 0 ? "मुनाफा" : "नुकसान"}।` : `${v.sym} closed. ${v.exit}. ${p} rupees ${(v.pnl || 0) >= 0 ? "profit" : "loss"}.`;
  }
  return a.text;
}
function speak(text, lang) {
  if (!("speechSynthesis" in window)) return;
  try {
    const u = new SpeechSynthesisUtterance(text);
    const v = VOICES().find(x => x.name === AL.voice);
    if (v) { u.voice = v; u.lang = v.lang; }
    speechSynthesis.speak(u);
  } catch { }
}
function playAlerts(list, mode = AL.sound) {
  if (mode === "off") return;
  let delay = 0;
  list.forEach(a => setTimeout(() => {
    const k = mood(a), style = mode === "both" ? "chime" : mode;
    let ms = 0; if (mode !== "voice") ms = playSound(k, style);
    if (mode === "voice" || mode === "both") { const vs = VOICES(), v = vs.find(x => x.name === AL.voice); setTimeout(() => speak(sayText(a, v ? v.lang : "en")), ms + 100); }
  }, (delay += 1)));
}
function renderAlerts() {
  const al = S.alerts || [];
  $("#alerts").innerHTML = al.length ? al.slice(0, 14).map(a => `<span class="a" data-id="${esc(a.id)}"><time>${a.t}</time><em>${esc(a.kind || "")}</em>${esc(a.text)}</span>`).join("")
    : `<span class="meta">No alerts yet · new ${S.config ? S.config.alert_score : 70}+ calls, confirmations and paper trades show up here</span>`;
  $("#alerts").onclick = e => { const a = e.target.closest(".a"); if (a && S.calls.find(c => c.id === a.dataset.id)) { openTab("cc"); select(a.dataset.id); } };
  const fresh = al.filter(a => !seenAlerts.has(a.t + a.id)); al.forEach(a => seenAlerts.add(a.t + a.id));
  const want = AL.what === "trades" ? fresh.filter(a => a.kind === "PAPER" || a.kind === "OPTION") : fresh;
  if (!firstLoad && want.length && AL.sound !== "off") playAlerts(want);
}

// =============== main loop ===============
let lastBf = "";
async function load() {
  try { S = await (await fetch("/api/state")).json(); } catch { $("#scaninfo").textContent = "⚠ Cannot reach the scanner (is the black window still open?)"; return; }
  if (S.status === "starting") { $("#cards").innerHTML = `<div class="empty">First scan running (30-60 sec)…</div>`; setTimeout(load, 4000); return; }
  if (S.settings_all) SETS = S.settings_all;
  if (S.settings) { SET = S.settings; SETS.live = SET; if (!DRAFT || !$("#view-setup").classList.contains("active")) DRAFT = JSON.parse(JSON.stringify(SETS[PROFILE] || SET)); }
  chartCache = {};
  renderHeader(); renderFeed(); renderStockPositions(); renderDesk(); renderPre(); renderAlerts();
  if ($("#view-opt").classList.contains("active")) renderOptions();
  if ($("#view-setup").classList.contains("active")) renderSetup();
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
