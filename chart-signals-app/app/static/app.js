const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const CLASS_NAMES = { forex: "Forex", index: "Indices", stock: "Stocks", crypto: "Crypto" };
const VERDICT = { positive_evidence: "Positive OOS evidence", weak_evidence: "Weak OOS evidence", no_evidence: "No demonstrated edge", insufficient_data: "Insufficient data", unknown: "Not backtested" };
const state = { cls: "all", bias: "all", signals: [], me: null, sample: null, pollTimer: null };
let token = localStorage.getItem("sl_token") || "";

async function api(path, opts = {}) {
  opts.headers = Object.assign({}, opts.headers, token ? { "X-Access-Token": token } : {});
  const r = await fetch(path, opts);
  if (r.status === 401) { $("#tokenGate").hidden = false; throw new Error("auth"); }
  if (!r.ok) { let d = ""; try { d = (await r.json()).detail; } catch (e) {} throw new Error(d || r.statusText); }
  return r.json();
}

function fmt(v) { if (v == null) return "-"; const a = Math.abs(v); return Number(v).toLocaleString(undefined, { maximumFractionDigits: a >= 1000 ? 1 : a >= 100 ? 2 : a >= 1 ? 4 : 6 }); }
function countUp(el, to) { const t0 = performance.now(); const dur = 700; const step = (t) => { const k = Math.min(1, (t - t0) / dur); el.textContent = Math.round(to * (1 - Math.pow(1 - k, 3))); if (k < 1) requestAnimationFrame(step); }; requestAnimationFrame(step); }

function spark(data, sig, big = false) {
  if (!data || data.length < 2) return "";
  const lv = sig.levels || {}; const W = 300, H = big ? 190 : 64, P = 4;
  const extra = big ? [lv.invalidation, lv.target_1, lv.target_2].filter((x) => x != null) : [];
  const all = data.concat(extra); const mn = Math.min(...all), mx = Math.max(...all), rg = mx - mn || 1;
  const x = (i) => P + (i / (data.length - 1)) * (W - 2 * P), y = (v) => H - P - ((v - mn) / rg) * (H - 2 * P);
  const pts = data.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const col = sig.bias === "bullish" ? "#7dff8a" : sig.bias === "bearish" ? "#ff4d7a" : "#22f0ff";
  const id = "g" + Math.random().toString(36).slice(2, 8);
  let lines = "";
  if (big) for (const [k, c, n] of [["invalidation", "#ff4d7a", "invalidation"], ["target_1", "#7dff8a", "target 1"], ["target_2", "#3be06b", "target 2"]]) if (lv[k] != null) lines += `<line x1="0" x2="${W}" y1="${y(lv[k])}" y2="${y(lv[k])}" stroke="${c}" stroke-dasharray="4 4" opacity=".8"/><text x="${W - 4}" y="${y(lv[k]) - 3}" fill="${c}" font-size="9" text-anchor="end">${n}</text>`;
  return `<svg class="${big ? "bigspark" : "spark"}" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none"><defs><linearGradient id="${id}" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="${col}" stop-opacity=".35"/><stop offset="1" stop-color="${col}" stop-opacity="0"/></linearGradient></defs><polygon points="${P},${H} ${pts} ${W - P},${H}" fill="url(#${id})"/>${lines}<polyline points="${pts}" fill="none" stroke="${col}" stroke-width="1.8" stroke-linejoin="round" style="filter:drop-shadow(0 0 4px ${col})"/></svg>`;
}

function ring(sig) {
  if (sig.confidence == null) return `<div class="ring" style="--p:${Math.min(100, sig.quality || 0)};--c:#46507a"><span>${sig.quality ?? 0}</span></div>`;
  const cls = sig.confidence >= 75 ? "high" : sig.confidence >= 60 ? "" : "low";
  return `<div class="ring ${cls}" style="--p:${sig.confidence}" title="Confidence (setup quality, capped by backtest evidence)"><span>${sig.confidence}</span></div>`;
}
const tfs = (s) => Object.entries(s.timeframes || {}).map(([k, v]) => `<span class="tf ${v}">${esc(k)} ${v === "up" ? "&#9650;" : v === "down" ? "&#9660;" : "&#9679;"}</span>`).join("");
const evid = (s) => `<span class="evid ${esc(s.evidence?.verdict)}" title="${esc(s.evidence?.summary || "")}">${esc(VERDICT[s.evidence?.verdict] || "")}</span>`;
const levels = (s) => { const l = s.levels; if (!l) return ""; const tg = (k, rk) => (l[k] != null ? `<div class="tg">${k === "target_1" ? "Target 1" : "Target 2"}${l[rk] ? ` (${l[rk]}R)` : ""}<b>${fmt(l[k])}</b></div>` : ""); const t1 = tg("target_1", "risk_reward_t1"), t2 = tg("target_2", "risk_reward_t2"); return `<div class="lv"><div>Reference<b>${fmt(l.reference_price)}</b></div><div class="inv">Invalidation<b>${fmt(l.invalidation)}</b></div>${t1}${t2 || (!t1 ? '<div class="tg" style="grid-column:span 2">Exit<b>Rule-based (no fixed target)</b></div>' : "")}</div>`; };
const stateTag = (s) => (s.setup_state ? `<span class="setup-state">${s.setup_state.state === "new" ? "new today" : `since ${esc(s.setup_state.since)} (${s.setup_state.sessions}d)`}</span>` : "");

function card(s, i) {
  const top = s.reasons?.[0]?.text || "";
  return `<article class="glass card ${s.bias}" data-sym="${esc(s.symbol)}" style="animation-delay:${Math.min(i, 24) * 35}ms">
  <div class="row"><div><div class="sym">${esc(s.symbol)}${s.synthetic ? '<span class="badge-demo">demo data</span>' : ""}</div><div class="nm">${esc(s.name)} &middot; ${esc(CLASS_NAMES[s.asset_class])}</div></div>${ring(s)}</div>
  <div class="row" style="align-items:center;margin-top:8px"><span><span class="tag ${s.bias}">${esc(s.label)}</span>${stateTag(s)}</span><span class="price">Price <b>${fmt(s.price)}</b></span></div>
  ${spark(s.spark, s)}
  <div class="tfs">${tfs(s)}<span class="tf">${esc(s.strategy.title)}${s.strategy.timeframe ? " &middot; " + esc(s.strategy.timeframe) : ""}</span></div>
  ${levels(s)}
  <p class="why">${esc(top)}</p>
  ${evid(s)}
  <div class="disc">${esc(s.disclaimer)}</div></article>`;
}

function renderStats(list) {
  const up = list.filter((s) => s.bias === "bullish").length, dn = list.filter((s) => s.bias === "bearish").length, nt = list.length - up - dn;
  $("#stats").innerHTML = `<div class="glass stat up"><span>Bullish setups</span><b>0</b></div><div class="glass stat dn"><span>Bearish setups</span><b>0</b></div><div class="glass stat nt"><span>No setup</span><b>0</b></div><div class="glass stat"><span>Markets covered</span><b>0</b></div>`;
  $$("#stats b").forEach((b, i) => countUp(b, [up, dn, nt, list.length][i]));
}

function renderChips() {
  const cls = ["all", "forex", "index", "stock", "crypto"];
  $("#classChips").innerHTML = cls.map((c) => `<button class="chip ${state.cls === c ? "on" : ""}" data-c="${c}">${c === "all" ? "All markets" : CLASS_NAMES[c]}</button>`).join("");
  $("#biasChips").innerHTML = [["all", "Any"], ["bullish", "Bullish"], ["bearish", "Bearish"], ["neutral", "No setup"]].map(([b, l]) => `<button class="chip ${state.bias === b ? "on" : ""}" data-b="${b}">${l}</button>`).join("");
}

function renderCards() {
  let list = state.signals.filter((s) => (state.cls === "all" || s.asset_class === state.cls) && (state.bias === "all" || s.bias === state.bias));
  $("#cards").innerHTML = list.length ? list.map(card).join("") : `<div class="glass empty" style="grid-column:1/-1"><p>No markets match this filter.</p></div>`;
}

async function loadSignals() {
  const d = await api("/api/signals");
  state.signals = d.signals;
  renderStats(d.signals); renderCards();
  const src = [...new Set(d.signals.map((s) => s.data_source))].join(", ");
  const demo = d.signals.some((s) => s.synthetic);
  $("#feedNote").innerHTML = d.scanning && !d.signals.length ? "Scanning markets..." : `${d.signals.length}/${d.total} markets loaded &middot; data: ${esc(src || "n/a")}${demo ? " &middot; <b style='color:var(--amber)'>some markets use offline demo data</b>" : ""}${d.scanning ? " &middot; refreshing..." : ""}`;
  if (!d.signals.length || d.scanning) { clearTimeout(state.pollTimer); state.pollTimer = setTimeout(loadSignals, 4000); }
  $("#longDisc").textContent = d.disclaimer;
}

function reasonsHtml(s) { return `<ul class="reasons">${(s.reasons || []).map((r, i) => `<li style="animation-delay:${i * 60}ms"><small>${esc(r.factor)}${r.weight ? ` &middot; weight ${r.weight}` : ""}</small>${esc(r.text)}</li>`).join("")}</ul>${s.reasons_truncated ? '<p class="muted small">Full reasoning is part of paid plans.</p>' : ""}`; }

function detailHtml(s) {
  const lv = s.levels;
  return `<button class="x" id="closeDrawer" aria-label="Close">&times;</button>
  <div class="row"><div><div class="sym" style="font-size:28px">${esc(s.symbol || "Chart")}</div><div class="nm">${esc(s.name || "")} ${s.asset_class ? "&middot; " + esc(CLASS_NAMES[s.asset_class]) : ""}</div></div>${ring(s)}</div>
  <p><span class="tag ${s.bias}">${esc(s.label)}</span> ${s.confidence_band ? `<span class="muted small"> &nbsp;Confidence: <b>${esc(s.confidence_band)}</b></span>` : ""}</p>
  ${s.spark ? spark(s.spark, s, true) : ""}
  <div class="tfs">${tfs(s)}</div>
  <p class="muted small">Timeframe confluence: <b>${s.confluence.aligned}/${s.confluence.of}</b> aligned with the ${s.bias === "bearish" ? "bearish" : "bullish"} reading. Strategy: <b>${esc(s.strategy.title)}</b>. ${esc(s.strategy.description)}</p>
  ${lv ? `<h3>Reference levels</h3>${levels(s)}<p class="muted small">Risk distance ${fmt(lv.risk_distance)} (${s.atr ? "ATR " + fmt(s.atr) : ""}). Nearest resistance ${fmt(lv.nearest_resistance)} &middot; nearest support ${fmt(lv.nearest_support)}.<br>${esc(lv.exit_model)}<br><i>Levels describe how the strategy is evaluated in backtests. They are illustrations, not instructions.</i></p>` : ""}
  <h3>Why this reading</h3>${reasonsHtml(s)}
  <h3>Backtest evidence for this market type</h3>${evid(s)}<p class="muted small">${esc(s.evidence?.summary || "")}</p>
  <div class="disc" style="font-size:12px">${esc(s.disclaimer_long)}</div>`;
}

function openDrawer(html) { const d = $("#drawer"); d.innerHTML = html; d.classList.add("open"); $("#scrim").classList.add("on"); d.setAttribute("aria-hidden", "false"); $("#closeDrawer").onclick = closeDrawer; }
function closeDrawer() { $("#drawer").classList.remove("open"); $("#scrim").classList.remove("on"); }

/* ---------- Chart Lab ---------- */
function setFile(f) {
  state.sample = null; state.file = f; if (!f) return;
  const url = URL.createObjectURL(f); const p = $("#preview"); p.src = url; p.hidden = false; $(".drop-inner").hidden = true; $("#analyze").disabled = false; $("#labErr").textContent = "";
}
async function analyze() {
  const btn = $("#analyze"); btn.disabled = true; btn.textContent = "Reading chart..."; $("#labErr").textContent = "";
  $("#labResult").innerHTML = `<div class="glass res"><div class="skeleton"></div></div>`;
  try {
    const fd = new FormData(); fd.append("file", state.file); fd.append("asset_class", $("#acSel").value); fd.append("symbol", $("#symIn").value);
    if ($("#phi").value) fd.append("price_high", $("#phi").value); if ($("#plo").value) fd.append("price_low", $("#plo").value);
    const s = await api("/api/analyze-chart", { method: "POST", body: fd });
    const im = s.image || {};
    $("#labResult").innerHTML = `<div class="glass res"><div class="row"><div><span class="tag ${s.bias}">${esc(s.label)}</span> <span class="muted small">${s.confidence_band ? "Confidence " + esc(s.confidence_band) : ""}</span><div class="nm" style="margin-top:6px">${esc(s.strategy.title)} &middot; ${esc(CLASS_NAMES[s.asset_class] || "")}${s.symbol ? " &middot; " + esc(s.symbol) : ""}</div></div>${ring(s)}</div>
    ${s.annotated_image ? `<img alt="Annotated chart" src="${s.annotated_image}">` : ""}
    <div class="tfs"><span class="tf">${esc(im.kind)} &middot; ${im.candles_read} points read</span><span class="tf">${esc(im.units)}</span><span class="tf">fidelity ${im.fidelity}</span>${im.detected_timeframe ? `<span class="tf">tf ${esc(im.detected_timeframe)}</span>` : ""}${im.detected_symbol ? `<span class="tf">detected ${esc(im.detected_symbol)}</span>` : ""}</div>
    ${(s.warnings || []).map((w) => `<div class="warn">${esc(w)}</div>`).join("")}
    ${s.cross_check ? `<div class="xcheck ${s.cross_check.relationship}">Live cross-check (${esc(s.cross_check.symbol)}, multi-timeframe): <b>${esc(s.cross_check.live_label)}</b> &middot; ${esc(s.cross_check.relationship)}</div>` : ""}
    ${levels(s)}<h3>Why this reading</h3>${reasonsHtml(s)}
    <p class="muted small">Calibration: ${esc(im.calibration_source)}. ${esc(s.evidence?.summary || "")}</p>
    <div class="disc" style="font-size:12px">${esc(s.disclaimer_long)}</div></div>`;
  } catch (e) { $("#labErr").textContent = e.message; $("#labResult").innerHTML = `<div class="glass empty"><p>${esc(e.message)}</p></div>`; }
  btn.disabled = false; btn.textContent = "Analyze chart";
}

/* ---------- Markets & Performance ---------- */
async function loadMarkets() {
  const d = await api("/api/markets");
  const by = {}; d.instruments.forEach((i) => (by[i.asset_class] ||= []).push(i));
  $("#marketsBody").innerHTML = `<h2>Market coverage</h2><p class="muted">Each asset class has its own strategy because the markets behave differently. Evidence badges come from the out-of-sample backtest.</p><div class="cls-grid">${d.asset_classes.map((c) => {
    const st = d.strategies[c];
    return `<div class="glass cls ${st.included ? "" : "locked"}"><h3>${CLASS_NAMES[c]} <span class="muted small">${by[c].length} markets${st.included ? "" : " &middot; not in your plan"}</span></h3><div class="tag neutral" style="display:inline-block">${esc(st.title)} &middot; ${esc((st.timeframe || "1h").toUpperCase())}</div><p class="muted small">${esc(st.description)}</p><span class="evid ${st.evidence.verdict}">${esc(st.evidence.label)}</span><div class="sy">${by[c].map((i) => `<span title="${esc(i.name)}">${esc(i.symbol)}</span>`).join("")}</div></div>`;
  }).join("")}</div>`;
}

function ciBar(t) {
  const [lo, hi] = t.avg_r_ci95; const span = 0.8; const pos = (v) => Math.max(0, Math.min(100, 50 + (v / span) * 50));
  return `<div class="ci"><span class="zero"></span><span class="bar" style="left:${pos(lo)}%;width:${Math.max(1, pos(hi) - pos(lo))}%"></span><span class="dot" style="left:${pos(t.avg_r)}%"></span></div><div class="muted small">Average R per trade ${t.avg_r >= 0 ? "+" : ""}${t.avg_r} (95% interval ${lo} to ${hi}). Bar crossing the dashed zero line means the result is not distinguishable from no edge.</div>`;
}
async function loadPerf() {
  const d = await api("/api/backtest"); const r = d.report;
  const rows = Object.entries(r.classes || {});
  $("#perfBody").innerHTML = `<h2>Backtest report</h2><div class="warn">${esc(d.note)} Parameters were chosen on the first ${Math.round((r.split || 0.6) * 100)}% of each market's history; results below are on the unseen remainder. Costs are included (round trip, bps: ${esc(JSON.stringify(r.cost_bps_round_trip))}). This report is published as-is, including the weak results.</div>
  ${rows.map(([c, v]) => { const t = v.test_out_of_sample, tr = v.train; const cell = (m) => `<td>${m.trades}</td><td>${(m.win_rate * 100).toFixed(0)}%</td><td class="${m.avg_r >= 0 ? "pos" : "neg"}">${m.avg_r >= 0 ? "+" : ""}${m.avg_r}</td><td>${m.profit_factor ?? "-"}</td><td>${m.max_drawdown_r}R</td>`;
    return `<div class="glass perf-card"><div class="row"><h3 style="margin:0">${CLASS_NAMES[c]}</h3><span class="evid ${v.verdict}">${esc(VERDICT[v.verdict])}</span></div>
    <table><tr><th></th><th>Trades</th><th>Win rate</th><th>Avg R</th><th>Profit factor</th><th>Max drawdown</th></tr><tr><td>Train (selection)</td>${cell(tr)}</tr><tr><td><b>Out-of-sample</b></td>${cell(t)}</tr></table>
    ${ciBar(t)}${v.caveat ? `<div class="cav">${esc(v.caveat)}</div>` : ""}<p class="muted small">${v.engine === "daily" ? "Daily strategy, test period starts " + esc(r.daily_split_date || "") + ". " : "Hourly strategy. "}${v.instruments} markets &middot; ${v.configs_tried} parameter sets tried &middot; params ${esc(JSON.stringify(v.params))}</p>
    ${v.score_calibration_all_data ? `<details><summary>Does a higher score mean better outcomes? (all data)</summary><table><tr><th>Score range</th><th>Trades</th><th>Win rate</th><th>Avg R</th></tr>${v.score_calibration_all_data.map((b) => `<tr><td>${b.score_range.join("-")}</td><td>${b.trades}</td><td>${(b.win_rate * 100).toFixed(0)}%</td><td>${b.avg_r}</td></tr>`).join("")}</table></details>` : ""}</div>`; }).join("")}
  <div class="disc">${esc(d.disclaimer)}</div>`;
}

/* ---------- wiring ---------- */
/* ---------- accounts & plans (public mode only) ---------- */
function toast(msg) { const t = $("#toast"); t.textContent = msg; t.hidden = false; setTimeout(() => (t.hidden = true), 4000); }
let authMode = "login";
function openAuth(mode = "login") {
  authMode = mode; $("#authTitle").textContent = mode === "login" ? "Sign in" : "Create account"; $("#termsRow").hidden = mode === "login";
  $("#authSwap").textContent = mode === "login" ? "Create an account instead" : "I already have an account"; $("#authErr").textContent = ""; $("#authGate").hidden = false;
}
async function submitAuth() {
  try {
    await api(`/api/auth/${authMode === "login" ? "login" : "signup"}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email: $("#authEmail").value, password: $("#authPw").value, accept_terms: $("#authTerms").checked }) });
    $("#authGate").hidden = true; await boot(); if ($("#tab-plans").classList.contains("active")) loadPlans();
  } catch (e) { $("#authErr").textContent = e.message; }
}
function renderAccount() {
  const m = state.me; const pub = m.mode === "public";
  $("#plansTab").hidden = !pub; $("#acctBtn").hidden = !pub;
  if (pub) $("#acctBtn").textContent = m.authenticated ? "Account" : "Sign in";
}
async function loadPlans() {
  const [d, me] = [await api("/api/billing/plans"), state.me];
  $("#plansBody").innerHTML = `<h2>Plans</h2><p class="muted">Every plan shows the same non-advisory market-condition information. Plans differ only in coverage and detail. ${d.enabled ? "" : "Billing is not enabled on this instance."}</p>
  <div class="plan-grid">${d.plans.map((p) => `<div class="glass plan ${me.tier === p.tier ? "current" : ""}"><h3 style="margin:0">${esc(p.name)}</h3><div class="pr">${esc(p.price)}</div><p class="muted small">${esc(p.blurb)}</p><ul>${p.features.map((f) => `<li>${esc(f)}</li>`).join("")}</ul>${me.tier === p.tier ? '<span class="pill">Current plan</span>' : p.purchasable ? `<button class="btn primary" data-plan="${p.tier}" ${d.enabled ? "" : "disabled"}>Choose ${esc(p.name)}</button>` : ""}</div>`).join("")}</div>
  <div class="disc">${esc(me.disclaimer)}</div>`;
  $$("[data-plan]").forEach((b) => (b.onclick = async () => { if (!me.authenticated) return openAuth("signup"); try { const r = await api("/api/billing/checkout", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tier: b.dataset.plan }) }); location.href = r.url; } catch (e) { toast(e.message); } }));
}
async function accountMenu() {
  if (!state.me.authenticated) return openAuth("login");
  const act = confirm(`Signed in as ${state.me.email}.\n\nOK = manage billing, Cancel = sign out`);
  if (act) { try { const r = await api("/api/billing/portal", { method: "POST" }); location.href = r.url; } catch (e) { toast(e.message); } }
  else { await api("/api/auth/logout", { method: "POST" }); await boot(); }
}

function setTab(t) { $$("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === t)); $$(".tab").forEach((s) => s.classList.toggle("active", s.id === "tab-" + t)); if (t === "markets") loadMarkets(); if (t === "perf") loadPerf(); if (t === "plans") loadPlans(); }

async function init() {
  if (!localStorage.getItem("sl_ack")) $("#gate").hidden = false;
  $("#ack").onclick = () => { localStorage.setItem("sl_ack", "1"); $("#gate").hidden = true; };
  $("#tokenGo").onclick = () => { token = $("#tokenIn").value; localStorage.setItem("sl_token", token); $("#tokenGate").hidden = true; boot(); };
  $("#tabs").onclick = (e) => e.target.dataset.tab && setTab(e.target.dataset.tab);
  $("#classChips").onclick = (e) => { if (e.target.dataset.c) { state.cls = e.target.dataset.c; renderChips(); renderCards(); } };
  $("#biasChips").onclick = (e) => { if (e.target.dataset.b) { state.bias = e.target.dataset.b; renderChips(); renderCards(); } };
  $("#cards").onclick = (e) => { const c = e.target.closest(".card"); if (c) { const s = state.signals.find((x) => x.symbol === c.dataset.sym); if (s) openDrawer(detailHtml(s)); } };
  $("#scrim").onclick = closeDrawer; document.addEventListener("keydown", (e) => e.key === "Escape" && closeDrawer());
  $("#rescan").onclick = async () => { await api("/api/scan", { method: "POST" }); $("#feedNote").textContent = "Rescanning..."; setTimeout(loadSignals, 3000); };
  const drop = $("#drop"), fi = $("#file");
  fi.onchange = () => setFile(fi.files[0]);
  ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (e) => setFile(e.dataTransfer.files[0]));
  document.addEventListener("paste", (e) => { const f = [...(e.clipboardData?.files || [])].find((x) => x.type.startsWith("image/")); if (f) { setTab("lab"); setFile(f); } });
  $("#analyze").onclick = analyze;
  $$("[data-sample]").forEach((b) => (b.onclick = async () => { const r = await fetch("/static/samples/" + b.dataset.sample); setFile(new File([await r.blob()], b.dataset.sample, { type: "image/png" })); }));
  $("#acctBtn").onclick = accountMenu; $("#authGo").onclick = submitAuth; $("#authClose").onclick = () => ($("#authGate").hidden = true);
  $("#authSwap").onclick = () => openAuth(authMode === "login" ? "signup" : "login");
  if (location.search.includes("checkout=success")) { toast("Thanks! Your plan will update in a moment."); history.replaceState({}, "", "/"); }
  renderChips();
  boot();
}
async function boot() {
  try {
    state.me = await api("/api/me");
    $("#tierPill").textContent = state.me.mode === "private" ? "PRIVATE" : state.me.tier.toUpperCase();
    renderAccount();
    $("#cards").innerHTML = '<div class="skeleton"></div>'.repeat(6);
    await loadSignals();
  } catch (e) { if (e.message !== "auth") $("#feedNote").textContent = e.message; }
}
init();
