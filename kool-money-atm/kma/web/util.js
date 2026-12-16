/* Kool Money ATM - shared constants, formatting helpers, settings store. */
(function () {
  'use strict';
  const K = (window.KMA = window.KMA || {});

  K.MODE_ORDER = ['scalp', 'day', 'intraday', 'swing', 'leap'];
  K.MODES = {
    scalp:    { label: 'Scalp',    color: '#ff5ea8', htf: '15m', ltf: '5m', desc: '15m trend / 5m entry - quick hits' },
    day:      { label: 'Day',      color: '#4cc9f0', htf: '1h',  ltf: '15m', desc: '1h trend / 15m entry - in and out today' },
    intraday: { label: 'Intraday', color: '#a78bfa', htf: '4h',  ltf: '1h', desc: '4h trend / 1h entry - a few hours to a day' },
    swing:    { label: 'Swing',    color: '#b6e04a', htf: '1d',  ltf: '4h', desc: 'Daily trend / 4h entry - hold for days' },
    leap:     { label: 'Leap',     color: '#ffa86b', htf: '1w',  ltf: '1d', desc: 'Weekly trend / daily entry - the big picture' },
  };

  K.CAT_ORDER = ['forex', 'metals', 'indices', 'crypto', 'stocks', 'energy'];
  K.CATS = {
    forex:   { label: 'Forex',   color: '#4f8cff', icon: 'forex' },
    metals:  { label: 'Metals',  color: '#f5b83d', icon: 'metals' },
    indices: { label: 'Indices', color: '#19c7b4', icon: 'indices' },
    crypto:  { label: 'Crypto',  color: '#ff8f3d', icon: 'crypto' },
    stocks:  { label: 'Stocks',  color: '#b46bff', icon: 'stocks' },
    energy:  { label: 'Energy',  color: '#c9805f', icon: 'energy' },
  };

  K.GRADES = ['A+', 'A', 'B', 'C'];
  K.gradeRank = (g) => Math.max(0, K.GRADES.indexOf(g));
  K.gradeKey = (g) => (g === 'A+' ? 'ap' : String(g || 'c').toLowerCase());

  K.STATUS = {
    setup:  { label: 'SETUP',   hint: 'Zone found, waiting for the trigger' },
    now:    { label: 'NOW',     hint: 'Trigger fired - actionable' },
    active: { label: 'ACTIVE',  hint: 'Trade is running' },
    tp1:    { label: 'TP1 HIT', hint: 'TP1 hit, stop at breakeven' },
    closed: { label: 'CLOSED',  hint: 'Finished' },
  };

  K.OUTCOME = {
    tp3: { label: 'TP3', cls: 'win' }, tp2: { label: 'TP2', cls: 'win' }, tp1: { label: 'TP1', cls: 'win' },
    be: { label: 'BE', cls: 'be' }, sl: { label: 'SL', cls: 'loss' }, expired: { label: 'EXPIRED', cls: 'be' },
  };

  K.KIND_COLORS = {
    structure: '#4cc9f0', location: '#a78bfa', trigger: '#ff5ea8', momentum: '#ffb347',
    levels: '#ffd23f', session: '#4fd6a0', prime: '#c084fc', risk: '#ff8a8a',
  };

  K.BREAKDOWN_ORDER = ['structure', 'location', 'trigger', 'momentum', 'levels', 'session', 'prime', 'risk'];
  K.BREAKDOWN_MAX = { structure: 22, location: 18, trigger: 18, momentum: 12, levels: 14, session: 6, prime: 4, risk: 6 };
  K.BREAKDOWN_HINT = {
    structure: 'Trend & market structure', location: 'Premium/discount, zones', trigger: 'Entry trigger quality',
    momentum: 'RSI / ADX / EMA push', levels: 'Round-number confluence', session: 'Active trading session',
    prime: 'Prime level bonus', risk: 'Stop size & reward ratio',
  };

  /* ---------- DOM + string helpers ---------- */
  K.$ = (sel, root) => (root || document).querySelector(sel);
  K.$$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  K.esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  K.ic = (name, cls) => `<svg class="ic ${cls || ''}" aria-hidden="true"><use href="#i-${name}"/></svg>`;
  K.clamp = (v, a, b) => Math.min(b, Math.max(a, v));

  /* ---------- number formatting ---------- */
  const nfCache = {};
  K.fmtPrice = (v, digits) => {
    if (v == null || Number.isNaN(Number(v))) return '-';
    const d = digits == null ? 2 : digits;
    const nf = nfCache[d] || (nfCache[d] = new Intl.NumberFormat('en-US', { minimumFractionDigits: d, maximumFractionDigits: d }));
    return nf.format(Number(v));
  };
  K.fmtMoney = (v, d) => {
    if (v == null || Number.isNaN(v)) return '-';
    const dec = d == null ? 2 : d;
    return (v < 0 ? '-$' : '$') + K.fmtPrice(Math.abs(v), dec);
  };
  K.fmtUnits = (n, unit) => {
    if (n == null || Number.isNaN(Number(n))) return '-';
    const v = Number(n);
    if (unit === '$') return '$' + K.fmtPrice(v, v >= 100 ? 0 : 2);
    return v.toFixed(1) + ' ' + (unit || '');
  };
  K.fmtR = (r, d) => {
    if (r == null || Number.isNaN(r)) return '-';
    const v = Number(r);
    return (v > 0 ? '+' : '') + v.toFixed(d == null ? 2 : d) + 'R';
  };
  K.fmtPct = (v, d) => (v == null ? '-' : (v * 100).toFixed(d == null ? 0 : d) + '%');
  K.fmtChange = (v) => (v == null ? '-' : (v > 0 ? '+' : '') + Number(v).toFixed(2) + '%');
  K.decimals = (step) => {
    const s = String(step);
    return s.includes('.') ? s.split('.')[1].length : 0;
  };

  K.ago = (ts, now) => {
    if (!ts) return '-';
    const n = now || Date.now() / 1000;
    const s = Math.max(0, Math.round(n - ts));
    if (s < 5) return 'just now';
    if (s < 60) return s + 's ago';
    if (s < 3600) return Math.floor(s / 60) + 'm ago';
    if (s < 86400) return Math.floor(s / 3600) + 'h ago';
    return Math.floor(s / 86400) + 'd ago';
  };
  const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const p2 = (n) => String(n).padStart(2, '0');
  K.fmtDate = (ts) => { const d = new Date(ts * 1000); return MON[d.getMonth()] + ' ' + d.getDate(); };
  K.fmtClock = (ts) => { const d = new Date(ts * 1000); return p2(d.getHours()) + ':' + p2(d.getMinutes()); };
  K.fmtDateTime = (ts) => K.fmtDate(ts) + ' ' + K.fmtClock(ts);

  /* ---------- settings ---------- */
  const DEFAULTS = {
    balance: 2000, riskPct: 1, notify: false, sound: false, vibrate: true,
    minGrade: 'B', hideSetups: false, accent: 'ocean',
    mode: 'all', cat: 'all', sort: 'score', group: false, aligned: false,
  };
  K.defaults = DEFAULTS;
  K.settings = Object.assign({}, DEFAULTS);
  try {
    const raw = JSON.parse(localStorage.getItem('kma.settings.v2') || '{}');
    Object.keys(DEFAULTS).forEach((k) => { if (raw[k] !== undefined && typeof raw[k] === typeof DEFAULTS[k]) K.settings[k] = raw[k]; });
  } catch (e) { /* ignore corrupt storage */ }
  K.saveSettings = () => {
    try { localStorage.setItem('kma.settings.v2', JSON.stringify(K.settings)); } catch (e) { /* private mode */ }
  };

  /* ---------- position sizing ---------- */
  K.calcLots = (sig, balance, riskPct) => {
    const sz = sig && sig.sizing;
    if (!sz || !(sz.risk_per_lot_usd > 0)) return null;
    const target = (balance * riskPct) / 100;
    const step = sz.lot_step || 0.01;
    const min = sz.min_lot || step;
    let lots = Math.floor(target / sz.risk_per_lot_usd / step + 1e-9) * step;
    lots = +lots.toFixed(K.decimals(step));
    let forced = false;
    if (lots < min) { lots = min; forced = true; }
    const risk = lots * sz.risk_per_lot_usd;
    return { lots, risk, target, forced, effPct: balance > 0 ? (risk / balance) * 100 : 0, dec: K.decimals(step) };
  };

  /* multiple of risk for each take-profit, derived from unit distances */
  K.tpR = (sig, n) => {
    const u = sig['tp' + n + '_units'];
    if (u != null && sig.risk_units > 0) return u / sig.risk_units;
    if (sig.risk_dist > 0 && sig['tp' + n] != null) return Math.abs(sig['tp' + n] - sig.entry) / sig.risk_dist;
    return null;
  };

  K.topReasons = (sig, n) => (sig.reasons || []).slice().sort((a, b) => (b.weight || 0) - (a.weight || 0)).slice(0, n);

  K.tradePlanText = (sig, balance, riskPct) => {
    const d = sig.digits;
    const lot = K.calcLots(sig, balance, riskPct);
    const lines = [];
    lines.push(`${sig.symbol} ${sig.direction} - ${sig.strategy_label || sig.strategy} (${(K.MODES[sig.mode] || {}).label || sig.mode} ${sig.htf}/${sig.ltf})`);
    lines.push(`Grade ${sig.grade} - score ${sig.score}/100 - status ${(K.STATUS[sig.status] || {}).label || sig.status}`);
    lines.push(`Entry: ${K.fmtPrice(sig.entry, d)}`);
    lines.push(`Stop:  ${K.fmtPrice(sig.stop, d)} (${K.fmtUnits(sig.risk_units, sig.unit)})`);
    [1, 2, 3].forEach((n) => {
      const r = K.tpR(sig, n);
      lines.push(`TP${n}:   ${K.fmtPrice(sig['tp' + n], d)} (${K.fmtUnits(sig['tp' + n + '_units'], sig.unit)}${r != null ? ', ' + r.toFixed(1) + 'R' : ''})`);
    });
    lines.push(`R:R to TP2: ${sig.rr}`);
    if (lot) lines.push(`Size: ${lot.lots.toFixed(lot.dec)} lots risking ${K.fmtMoney(lot.risk)} (${lot.effPct.toFixed(2)}% of ${K.fmtMoney(balance, 0)})`);
    if (sig.note) lines.push(`Why: ${sig.note}`);
    lines.push('Kool Money ATM - ideas, not financial advice.');
    return lines.join('\n');
  };
})();
