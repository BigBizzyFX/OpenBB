/* Kool Money ATM - mock backend. Implements docs/API.md by overriding fetch() for /api/* paths.
   Loaded on demand: ?mock=1 in the URL, or when the first /api/state request fails.  */
(function () {
  'use strict';
  const K = window.KMA;
  const LOAD = Math.floor(Date.now() / 1000);
  const QS = new URLSearchParams(location.search);
  const DEMO = QS.get('demo') === '1';

  /* ---------- seeded randomness ---------- */
  function hash(str) {
    let h = 2166136261;
    for (let i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 16777619); }
    return h >>> 0;
  }
  function rng(seed) {
    let a = typeof seed === 'string' ? hash(seed) : seed;
    return function () {
      a |= 0; a = (a + 0x6D2B79F5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  const pick = (r, arr) => arr[Math.floor(r() * arr.length)];
  const between = (r, a, b) => a + r() * (b - a);

  /* ---------- universe ---------- */
  // [symbol, name, category, price, digits, unit, unit_size, usd per 1.0 price move per lot, vol %/hour, round step, sizing extras]
  const U = [
    ['EURUSD', 'Euro / US Dollar', 'forex', 1.0842, 5, 'pips', 0.0001, 100000, 0.045, 0.01],
    ['GBPUSD', 'British Pound / US Dollar', 'forex', 1.2715, 5, 'pips', 0.0001, 100000, 0.05, 0.01],
    ['USDJPY', 'US Dollar / Japanese Yen', 'forex', 151.42, 3, 'pips', 0.01, 660, 0.05, 1],
    ['AUDUSD', 'Australian Dollar / US Dollar', 'forex', 0.6571, 5, 'pips', 0.0001, 100000, 0.05, 0.01],
    ['USDCAD', 'US Dollar / Canadian Dollar', 'forex', 1.3612, 5, 'pips', 0.0001, 73500, 0.04, 0.01],
    ['USDCHF', 'US Dollar / Swiss Franc', 'forex', 0.8821, 5, 'pips', 0.0001, 113000, 0.04, 0.01],
    ['NZDUSD', 'New Zealand Dollar / US Dollar', 'forex', 0.6012, 5, 'pips', 0.0001, 100000, 0.05, 0.01],
    ['EURJPY', 'Euro / Japanese Yen', 'forex', 164.2, 3, 'pips', 0.01, 660, 0.06, 1],
    ['GBPJPY', 'British Pound / Japanese Yen', 'forex', 192.6, 3, 'pips', 0.01, 660, 0.07, 1],
    ['XAUUSD', 'Gold', 'metals', 2658.4, 2, 'pips', 0.1, 100, 0.12, 50],
    ['XAGUSD', 'Silver', 'metals', 31.245, 3, 'pips', 0.001, 5000, 0.22, 1],
    ['US500', 'S&P 500', 'indices', 5948.2, 1, 'pts', 1, 1, 0.1, 100],
    ['US100', 'Nasdaq 100', 'indices', 21420.5, 1, 'pts', 1, 1, 0.14, 500],
    ['US30', 'Dow Jones 30', 'indices', 43850.0, 1, 'pts', 1, 1, 0.1, 500],
    ['GER40', 'DAX 40', 'indices', 20180.3, 1, 'pts', 1, 1, 0.11, 500],
    ['UK100', 'FTSE 100', 'indices', 8320.4, 1, 'pts', 1, 1, 0.08, 100],
    ['JP225', 'Nikkei 225', 'indices', 39210.0, 1, 'pts', 1, 1, 0.13, 500],
    ['BTCUSD', 'Bitcoin', 'crypto', 97250.0, 2, '$', 1, 1, 0.45, 1000],
    ['ETHUSD', 'Ethereum', 'crypto', 3652.4, 2, '$', 1, 1, 0.55, 100],
    ['SOLUSD', 'Solana', 'crypto', 218.45, 2, '$', 1, 1, 0.7, 10],
    ['XRPUSD', 'XRP', 'crypto', 2.3841, 4, '$', 1, 1, 0.7, 0.1],
    ['AAPL', 'Apple Inc.', 'stocks', 247.82, 2, '$', 1, 1, 0.25, 5, { min_lot: 1, lot_step: 1, contract_size: 1 }],
    ['NVDA', 'NVIDIA Corp.', 'stocks', 134.21, 2, '$', 1, 1, 0.4, 10, { min_lot: 1, lot_step: 1, contract_size: 1 }],
    ['TSLA', 'Tesla Inc.', 'stocks', 352.14, 2, '$', 1, 1, 0.5, 10, { min_lot: 1, lot_step: 1, contract_size: 1 }],
    ['MSFT', 'Microsoft Corp.', 'stocks', 438.52, 2, '$', 1, 1, 0.22, 10, { min_lot: 1, lot_step: 1, contract_size: 1 }],
    ['AMZN', 'Amazon.com', 'stocks', 224.63, 2, '$', 1, 1, 0.28, 5, { min_lot: 1, lot_step: 1, contract_size: 1 }],
    ['META', 'Meta Platforms', 'stocks', 612.3, 2, '$', 1, 1, 0.3, 10, { min_lot: 1, lot_step: 1, contract_size: 1 }],
    ['USOIL', 'WTI Crude Oil', 'energy', 69.42, 2, 'pips', 0.01, 1000, 0.2, 5],
    ['UKOIL', 'Brent Crude Oil', 'energy', 73.1, 2, 'pips', 0.01, 1000, 0.2, 5],
    ['NATGAS', 'Natural Gas', 'energy', 3.412, 3, 'pips', 0.001, 10000, 0.4, 0.5],
  ];
  const SPEC = {};
  U.forEach((u) => {
    SPEC[u[0]] = { s: u[0], n: u[1], c: u[2], p: u[3], d: u[4], u: u[5], us: u[6], pv: u[7], vol: u[8], step: u[9],
      sz: Object.assign({ min_lot: 0.01, lot_step: 0.01, contract_size: u[2] === 'forex' ? 100000 : u[2] === 'metals' ? 100 : 1 }, u[10] || {}) };
  });

  const TF = { scalp: 300, day: 900, intraday: 3600, swing: 14400, leap: 86400 };
  const STRAT = {
    liquidity_sweep: 'Liquidity sweep reversal', ob_retest: 'Order block retest', trend_pullback: 'Trend pullback to EMA',
    round_bounce: 'Round number rejection', breakout_retest: 'Breakout & retest', fvg_entry: 'Fair value gap entry',
  };
  const STRAT_KEYS = Object.keys(STRAT);

  // symbol -> [mode, direction, status, strategy]
  const PLAN = {
    EURUSD: [['scalp', 'SELL', 'now', 'liquidity_sweep'], ['day', 'SELL', 'now', 'ob_retest'], ['intraday', 'SELL', 'setup', 'trend_pullback']],
    XAUUSD: [['scalp', 'BUY', 'now', 'round_bounce'], ['day', 'BUY', 'active', 'ob_retest'], ['intraday', 'BUY', 'now', 'fvg_entry'], ['swing', 'BUY', 'setup', 'trend_pullback']],
    NVDA: [['day', 'BUY', 'now', 'breakout_retest'], ['intraday', 'BUY', 'active', 'trend_pullback'], ['swing', 'BUY', 'tp1', 'breakout_retest']],
    BTCUSD: [['scalp', 'BUY', 'now', 'round_bounce'], ['day', 'BUY', 'setup', 'liquidity_sweep']],
    USDJPY: [['day', 'SELL', 'now', 'liquidity_sweep'], ['intraday', 'SELL', 'active', 'ob_retest']],
    US100: [['intraday', 'BUY', 'now', 'trend_pullback'], ['swing', 'BUY', 'setup', 'fvg_entry']],
    GBPJPY: [['scalp', 'BUY', 'setup', 'fvg_entry'], ['day', 'BUY', 'now', 'trend_pullback']],
    GBPUSD: [['scalp', 'SELL', 'active', 'liquidity_sweep']],
    AUDUSD: [['day', 'BUY', 'setup', 'ob_retest']],
    USDCAD: [['scalp', 'BUY', 'now', 'round_bounce']],
    USDCHF: [['swing', 'SELL', 'setup', 'trend_pullback']],
    NZDUSD: [['intraday', 'BUY', 'tp1', 'breakout_retest']],
    EURJPY: [['day', 'SELL', 'setup', 'fvg_entry']],
    XAGUSD: [['day', 'BUY', 'now', 'liquidity_sweep']],
    US500: [['scalp', 'SELL', 'setup', 'ob_retest'], ['swing', 'BUY', 'active', 'trend_pullback']],
    US30: [['day', 'SELL', 'now', 'round_bounce']],
    GER40: [['intraday', 'BUY', 'setup', 'breakout_retest']],
    UK100: [['leap', 'SELL', 'setup', 'trend_pullback']],
    JP225: [['scalp', 'BUY', 'now', 'liquidity_sweep']],
    ETHUSD: [['day', 'SELL', 'now', 'ob_retest']],
    SOLUSD: [['intraday', 'BUY', 'active', 'fvg_entry']],
    XRPUSD: [['scalp', 'BUY', 'setup', 'round_bounce']],
    AAPL: [['swing', 'BUY', 'setup', 'trend_pullback']],
    TSLA: [['day', 'SELL', 'now', 'breakout_retest']],
    MSFT: [['leap', 'BUY', 'active', 'trend_pullback']],
    AMZN: [['intraday', 'BUY', 'setup', 'ob_retest']],
    META: [['day', 'BUY', 'setup', 'fvg_entry']],
    USOIL: [['scalp', 'SELL', 'now', 'liquidity_sweep']],
    UKOIL: [['swing', 'BUY', 'now', 'round_bounce']],
    NATGAS: [['intraday', 'SELL', 'setup', 'trend_pullback']],
  };

  const ROUND = (v, d) => +Number(v).toFixed(d);

  /* ---------- candles + chart furniture ---------- */
  const chartCache = {};
  function biasFor(sym, mode) {
    const p = (PLAN[sym] || []).find((x) => x[0] === mode);
    if (p) return p[1] === 'BUY' ? 1 : -1;
    return rng(sym + mode + 'bias')() > 0.5 ? 1 : -1;
  }

  function ema(values, period) {
    const k = 2 / (period + 1);
    const out = [];
    let prev = null;
    values.forEach((v, i) => {
      if (i < period - 1) { out.push(null); return; }
      if (prev == null) prev = values.slice(0, period).reduce((a, b) => a + b, 0) / period;
      else prev = v * k + prev * (1 - k);
      out.push(ROUND(prev, 8));
    });
    return out;
  }

  function buildChart(sym, mode) {
    const key = sym + ':' + mode;
    if (chartCache[key]) return chartCache[key];
    const sp = SPEC[sym];
    const r = rng(key + 'candles');
    const tf = TF[mode];
    const N = 220;
    const vol = (sp.vol / 100) * Math.sqrt(tf / 3600);
    const bias = biasFor(sym, mode);
    let p = 1;
    const raw = [];
    let regime = bias;
    for (let i = 0; i < N; i++) {
      if (r() < 0.04) regime = r() < 0.65 ? bias : -bias;
      const o = p;
      const ret = (r() + r() + r() - 1.5) * vol * 1.7 + regime * vol * 0.12;
      const c = o * (1 + ret);
      const hi = Math.max(o, c) * (1 + r() * vol * 0.7);
      const lo = Math.min(o, c) * (1 - r() * vol * 0.7);
      raw.push([o, hi, lo, c, Math.round(300 + r() * 2400)]);
      p = c;
    }
    const scale = sp.p / raw[N - 1][3];
    const end = Math.floor(LOAD / tf) * tf;
    const candles = raw.map((c, i) => [end - (N - 1 - i) * tf, ROUND(c[0] * scale, sp.d), ROUND(c[1] * scale, sp.d), ROUND(c[2] * scale, sp.d), ROUND(c[3] * scale, sp.d), c[4]]);
    const closes = candles.map((c) => c[4]);

    let atr = 0;
    for (let i = N - 14; i < N; i++) atr += Math.max(candles[i][2] - candles[i][3], Math.abs(candles[i][2] - candles[i - 1][4]), Math.abs(candles[i][3] - candles[i - 1][4]));
    atr /= 14;

    const swings = [];
    let lastH = null, lastL = null;
    for (let i = 5; i < N - 5; i++) {
      const c = candles[i];
      const isH = [1, 2, 3, 4, 5].every((k) => c[2] >= candles[i - k][2] && c[2] > candles[i + k][2]);
      const isL = [1, 2, 3, 4, 5].every((k) => c[3] <= candles[i - k][3] && c[3] < candles[i + k][3]);
      if (isH) { swings.push({ t: c[0], price: c[2], type: lastH != null && c[2] > lastH ? 'HH' : 'LH' }); lastH = c[2]; }
      if (isL) { swings.push({ t: c[0], price: c[3], type: lastL != null && c[3] > lastL ? 'HL' : 'LL' }); lastL = c[3]; }
    }
    const recentSw = swings.filter((s) => s.t >= candles[N - 130][0]);

    const win = candles.slice(N - 130);
    const hi = Math.max(...win.map((c) => c[2]));
    const lo = Math.min(...win.map((c) => c[3]));
    const levels = [];
    const step = sp.step;
    const first = Math.floor((lo - step) / step) * step;
    const sub = (m) => ROUND(m, 8);
    for (let v = first; v <= hi + step; v = sub(v + step / 10)) {
      if (v < lo - atr * 2 || v > hi + atr * 2) continue;
      const units = Math.round(v / (step / 10));
      let kind = null, label = null;
      if (units % 10 === 0) { kind = 'round3'; }
      else if (units % 5 === 0) { kind = 'round2'; }
      else if (units % 2 === 0 && (hi - lo) / step < 3) { kind = 'prime'; }
      else if ((hi - lo) / step < 2.2) { kind = 'round1'; }
      if (!kind) continue;
      if (kind === 'prime' && !(units % 10 === 2 || units % 10 === 8)) continue;
      label = K.fmtPrice(v, Math.max(0, sp.d - 1));
      levels.push({ price: ROUND(v, sp.d), kind, label, strength: kind === 'round3' ? 3 : kind === 'round2' ? 2 : 1 });
    }
    const hs = recentSw.filter((s) => s.type === 'HH' || s.type === 'LH').slice(-1)[0];
    const ls = recentSw.filter((s) => s.type === 'HL' || s.type === 'LL').slice(-1)[0];
    if (hs) levels.push({ price: hs.price, kind: 'swing_high', label: 'Swing high', strength: 1 });
    if (ls) levels.push({ price: ls.price, kind: 'swing_low', label: 'Swing low', strength: 1 });
    const day = candles.slice(N - 100, N - 30);
    levels.push({ price: Math.max(...day.map((c) => c[2])), kind: 'pdh', label: 'PDH', strength: 2 });
    levels.push({ price: Math.min(...day.map((c) => c[3])), kind: 'pdl', label: 'PDL', strength: 2 });

    const zones = [];
    const zr = rng(key + 'zones');
    const kinds = ['ob_bull', 'ob_bear', 'fvg_bull', 'fvg_bear'];
    for (let k = 0; k < 4; k++) {
      const idx = N - 100 + Math.floor(zr() * 80);
      const c = candles[idx];
      const kind = kinds[Math.floor(zr() * 4)];
      const fvg = kind.startsWith('fvg');
      zones.push({ from: c[3], to: fvg ? c[3] + (c[2] - c[3]) * 0.55 : c[2], kind, t0: c[0] });
    }
    const mid = (hi + lo) / 2;
    zones.push({ from: ROUND(mid + (hi - mid) * 0.1, sp.d), to: ROUND(hi, sp.d), kind: 'premium', t0: win[0][0] });
    zones.push({ from: ROUND(lo, sp.d), to: ROUND(mid - (mid - lo) * 0.1, sp.d), kind: 'discount', t0: win[0][0] });

    const out = { candles, closes, atr, swings: recentSw, levels, zones, ema: { fast: ema(closes, 9), slow: ema(closes, 21) } };
    chartCache[key] = out;
    return out;
  }

  /* ---------- signals ---------- */
  function scoreToGrade(s) { return s >= 85 ? 'A+' : s >= 75 ? 'A' : s >= 65 ? 'B' : 'C'; }

  function makeBreakdown(r, score) {
    const mx = K.BREAKDOWN_MAX;
    const keys = K.BREAKDOWN_ORDER;
    const b = {};
    let sum = 0;
    keys.forEach((k) => { b[k] = Math.max(0, Math.min(mx[k], Math.round(mx[k] * (score / 100) * between(r, 0.75, 1.25)))); sum += b[k]; });
    let guard = 0;
    while (sum !== score && guard++ < 400) {
      const k = pick(r, keys);
      if (sum < score && b[k] < mx[k]) { b[k]++; sum++; }
      else if (sum > score && b[k] > 0) { b[k]--; sum--; }
    }
    return b;
  }

  function makeReasons(r, sp, dir, strat, b, round) {
    const buy = dir === 'BUY';
    const pool = [
      ['structure', `${buy ? 'Higher highs & higher lows' : 'Lower highs & lower lows'}`],
      ['structure', `Break of structure ${buy ? 'up' : 'down'}`],
      ['structure', `Swept ${buy ? 'PDL' : 'PDH'} ${K.fmtPrice(sp.p, sp.d)}`],
      ['location', buy ? 'In discount zone' : 'In premium zone'],
      ['location', buy ? 'Bullish order block retest' : 'Bearish order block retest'],
      ['trigger', buy ? 'Bullish engulfing on entry TF' : 'Bearish engulfing on entry TF'],
      ['trigger', 'Rejection wick at level'],
      ['momentum', buy ? 'RSI turning up from 40' : 'RSI turning down from 60'],
      ['momentum', 'ADX above 22 - trend has fuel'],
      ['momentum', buy ? 'Price above EMA 21' : 'Price below EMA 21'],
      ['levels', `At round number ${round.label}`],
      ['levels', `Tier ${round.tier} level ${round.label} nearby`],
      ['session', 'London / New York overlap'],
      ['session', 'Active session volume'],
      ['prime', 'Prime level confluence'],
      ['risk', 'Tight stop behind the wick'],
    ];
    const chosen = [];
    pool.sort(() => r() - 0.5);
    ['structure', 'location', 'trigger', 'momentum', 'levels'].forEach((k) => { const e = pool.find((p) => p[0] === k && !chosen.includes(p)); if (e) chosen.push(e); });
    for (let i = 0; i < 2; i++) { const e = pool.find((p) => !chosen.includes(p)); if (e) chosen.push(e); }
    return chosen.map(([kind, tag]) => ({ tag, kind, weight: Math.max(1, Math.round((b[kind] || 3) * between(r, 0.6, 1))) }));
  }

  function makeSignal(o) {
    const sp = SPEC[o.sym];
    const r = o.r;
    const mode = o.mode;
    const dir = o.dir === 'BUY' ? 1 : -1;
    const d = sp.d;
    const atr = o.atr;
    const price = o.price;
    const modeMult = { scalp: 1.2, day: 1.35, intraday: 1.5, swing: 1.7, leap: 1.9 }[mode];
    const riskRaw = atr * modeMult * between(r, 0.85, 1.25);
    const rrTarget = between(r, 1.8, 3.6);
    const rr0 = ROUND(rrTarget, 1);
    const tp1m = between(r, 1.0, 1.4);
    let entry;
    let pnl = 0;
    const status = o.status;
    if (status === 'now') entry = price - dir * riskRaw * between(r, -0.05, 0.1);
    else if (status === 'setup') entry = price - dir * riskRaw * between(r, 0.1, 0.45);
    else if (status === 'active') { pnl = between(r, -0.35, 0.8); entry = price - dir * pnl * riskRaw; }
    else { pnl = between(r, tp1m + 0.1, tp1m + 0.7); entry = price - dir * pnl * riskRaw; }
    entry = ROUND(entry, d);
    const stop = ROUND(entry - dir * riskRaw, d);
    const riskDist = ROUND(Math.abs(entry - stop), d + 1);
    const tp1 = ROUND(entry + dir * riskRaw * tp1m, d);
    const tp2 = ROUND(entry + dir * riskRaw * rr0, d);
    const tp3 = ROUND(entry + dir * riskRaw * (rr0 + between(r, 1.0, 1.8)), d);
    const rr = ROUND(Math.abs(tp2 - entry) / Math.max(1e-12, Math.abs(entry - stop)), 1);
    const u = (v) => ROUND(Math.abs(v - entry) / sp.us, 1);
    const score = o.score;
    const b = makeBreakdown(r, score);
    const step = sp.step;
    const nearR3 = Math.round(entry / step) * step;
    const useHalf = Math.abs(entry - nearR3) > Math.abs(entry - (Math.round(entry / (step / 2)) * (step / 2)));
    const rp = useHalf ? Math.round(entry / (step / 2)) * (step / 2) : nearR3;
    const round = { price: ROUND(rp, d), tier: useHalf ? 2 : 3, label: K.fmtPrice(rp, Math.max(0, d - 1)) };
    const strat = o.strat;
    const buy = dir === 1;
    const created = LOAD - Math.round({ now: between(r, 120, 1800), setup: between(r, 300, 5400), active: between(r, 3600, 21600), tp1: between(r, 7200, 28800) }[status] || 600);
    const sig = {
      id: `${o.sym}:${mode}:${created}`, symbol: o.sym, name: sp.n, category: sp.c,
      mode, htf: K.MODES[mode].htf, ltf: K.MODES[mode].ltf, direction: o.dir, status,
      strategy: strat, strategy_label: STRAT[strat], grade: scoreToGrade(score), score,
      price: ROUND(price, d), entry, stop, tp1, tp2, tp3, rr, risk_dist: riskDist,
      digits: d, unit: sp.u, unit_size: sp.us, risk_units: ROUND(riskDist / sp.us, 1),
      tp1_units: u(tp1), tp2_units: u(tp2), tp3_units: u(tp3),
      reasons: makeReasons(r, sp, o.dir, strat, b, round), breakdown: b,
      htf_trend: buy ? 'up' : 'down', rsi: ROUND(buy ? between(r, 42, 66) : between(r, 34, 58), 1), adx: ROUND(between(r, 18, 36), 1), atr: ROUND(atr, d + 1),
      round_level: round, super: false, agree: 1, agree_modes: [mode],
      created_at: created, updated_at: LOAD - Math.round(between(r, 10, 240)),
      pnl_r: status === 'active' || status === 'tp1' ? ROUND(pnl, 2) : null,
      outcome: null, closed_at: null, closed_r: null,
      sizing: { risk_per_lot_usd: ROUND(riskDist * sp.pv, 2), min_lot: sp.sz.min_lot, lot_step: sp.sz.lot_step, contract_size: sp.sz.contract_size },
      note: '',
    };
    sig.note = `${buy ? 'Buy' : 'Sell'} ${sp.n} ${status === 'setup' ? 'if price reaches' : 'around'} ${K.fmtPrice(entry, d)} (${STRAT[strat].toLowerCase()}). Stop ${buy ? 'below' : 'above'} ${K.fmtPrice(stop, d)}; first target ${K.fmtPrice(tp1, d)}. ${round.tier === 3 ? 'A major round number sits right here, which is why price tends to react.' : 'The half-number level nearby adds extra confluence.'}`;
    return sig;
  }

  let LIVE = null;
  function buildLive() {
    if (LIVE) return LIVE;
    const sigs = [];
    Object.keys(PLAN).forEach((sym) => {
      PLAN[sym].forEach(([mode, dir, status, strat], i) => {
        const r = rng(sym + mode + 'sig');
        const ch = buildChart(sym, mode);
        const total = PLAN[sym].filter((p) => p[1] === dir).length;
        let score = Math.round(between(r, 52, 83));
        if (total >= 3) score = Math.round(between(r, 82, 93));
        else if (total === 2) score = Math.round(between(r, 70, 86));
        if (sym === 'XAUUSD' && mode === 'day') score = 91;
        sigs.push(makeSignal({ sym, mode, dir, status, strat, r, atr: ch.atr, price: ch.closes[ch.closes.length - 1], score }));
      });
    });
    sigs.forEach((s) => {
      const same = sigs.filter((x) => x.symbol === s.symbol && x.direction === s.direction);
      s.agree = same.length;
      s.agree_modes = K.MODE_ORDER.filter((m) => same.some((x) => x.mode === m));
      s.super = same.length >= 3;
    });
    LIVE = sigs;
    return sigs;
  }

  function livePrice(sym, base) {
    const sp = SPEC[sym];
    const ph = hash(sym) % 100;
    const t = Date.now() / 1000;
    const j = Math.sin(t / 23 + ph) * 0.5 + Math.sin(t / 7.3 + ph * 2) * 0.5;
    return ROUND(base + j * sp.p * sp.vol * 0.0009, sp.d);
  }

  function liveSignals() {
    return buildLive().map((s) => {
      const p = livePrice(s.symbol, s.price);
      const dir = s.direction === 'BUY' ? 1 : -1;
      const out = Object.assign({}, s, { price: p });
      if (s.pnl_r != null) out.pnl_r = ROUND(((p - s.entry) * dir) / s.risk_dist, 2);
      out.updated_at = Math.floor(Date.now() / 1000) - ((hash(s.id) % 90) + 5);
      return out;
    });
  }

  /* ---------- alerts ---------- */
  const ALERTS = [];
  let alertId = 0;
  let unread = 3;
  function alertFor(sig, type) {
    const buy = sig.direction;
    const titles = {
      super: `SUPER TRADE ${sig.symbol} ${buy}`, new: `New ${sig.grade} idea: ${sig.symbol} ${buy}`,
      tp1: `TP1 hit: ${sig.symbol} ${buy}`, tp2: `TP2 hit: ${sig.symbol} ${buy}`, tp3: `TP3 hit: ${sig.symbol} ${buy}`,
      sl: `Stopped out: ${sig.symbol} ${buy}`, be: `Breakeven: ${sig.symbol} ${buy}`, expired: `Expired: ${sig.symbol} ${buy}`,
    };
    const bodies = {
      super: `${sig.agree} modes agree - ${K.MODES[sig.mode].label} entry ${K.fmtPrice(sig.entry, sig.digits)}, stop ${K.fmtPrice(sig.stop, sig.digits)}.`,
      new: `${sig.strategy_label} on ${K.MODES[sig.mode].label}. Entry ${K.fmtPrice(sig.entry, sig.digits)}, R:R ${sig.rr}.`,
      tp1: 'Stop moved to breakeven. Let the rest run.', tp2: 'Nice - second target reached.', tp3: 'Full target hit. Clean trade.',
      sl: 'Stop hit - small loss, on to the next one.', be: 'Closed at breakeven after TP1.', expired: 'Setup timed out before the trigger.',
    };
    return { id: ++alertId, ts: Math.floor(Date.now() / 1000), type, title: titles[type], body: bodies[type], symbol: sig.symbol, mode: sig.mode, signal_id: sig.id };
  }

  function seedAlerts() {
    const sigs = buildLive();
    const r = rng('alerts');
    const types = ['super', 'new', 'tp1', 'new', 'sl', 'tp2', 'new', 'super', 'be', 'new', 'tp3', 'expired'];
    types.slice().reverse().forEach((t, i) => {
      const pool = t === 'super' ? sigs.filter((s) => s.super) : sigs;
      const a = alertFor(pick(r, pool), t);
      a.ts = LOAD - (types.length - i) * 840 - Math.round(r() * 300);
      ALERTS.unshift(a);
    });
  }

  function fire(type) {
    const sigs = buildLive();
    const r = rng('fire' + Date.now());
    const t = type || pick(r, ['new', 'new', 'tp1', 'super', 'sl', 'new']);
    const pool = t === 'super' ? sigs.filter((s) => s.super) : sigs;
    const a = alertFor(pick(r, pool), t);
    ALERTS.unshift(a);
    unread++;
    return a;
  }

  /* ---------- log ---------- */
  let LOG = null;
  function buildLog() {
    if (LOG) return LOG;
    const r = rng('journal');
    const rows = [];
    const syms = Object.keys(PLAN);
    for (let i = 0; i < 84; i++) {
      const sym = pick(r, syms);
      const sp = SPEC[sym];
      const mode = pick(r, K.MODE_ORDER);
      const dir = r() > 0.5 ? 'BUY' : 'SELL';
      const w = r();
      const outcome = w < 0.22 ? 'tp1' : w < 0.34 ? 'tp2' : w < 0.4 ? 'tp3' : w < 0.52 ? 'be' : w < 0.94 ? 'sl' : 'expired';
      const atr = sp.p * (sp.vol / 100) * Math.sqrt(TF[mode] / 3600) * 1.1;
      const sig = makeSignal({ sym, mode, dir, status: 'now', strat: pick(r, STRAT_KEYS), r, atr, price: sp.p * (1 + (r() - 0.5) * 0.02), score: Math.round(between(r, 60, 92)) });
      const closedAt = LOAD - Math.round(Math.pow(r(), 1.4) * 33 * 86400) - 1200;
      const tpr = (n) => ROUND(Math.abs(sig['tp' + n] - sig.entry) / sig.risk_dist, 1);
      const cr = { tp1: tpr(1), tp2: tpr(2), tp3: tpr(3), be: 0, sl: -1, expired: ROUND((r() - 0.5) * 0.5, 1) }[outcome];
      Object.assign(sig, {
        status: 'closed', outcome, closed_at: closedAt, closed_r: cr, pnl_r: cr, created_at: closedAt - Math.round(between(r, 1800, 80000)),
        price: outcome === 'sl' ? sig.stop : outcome === 'be' || outcome === 'expired' ? sig.entry : sig[outcome], id: `${sym}:${mode}:${closedAt - 5000}`,
      });
      rows.push(sig);
    }
    rows.sort((a, b) => b.closed_at - a.closed_at);
    LOG = rows;
    return rows;
  }

  function sinceFor(range) {
    if (range === 'today') { const d = new Date(); d.setHours(0, 0, 0, 0); return Math.floor(d.getTime() / 1000); }
    if (range === '7d') return LOAD - 7 * 86400;
    if (range === '30d') return LOAD - 30 * 86400;
    return 0;
  }

  function agg(list) {
    const closed = list.length;
    const wins = list.filter((x) => x.closed_r > 0.05 && x.outcome !== 'expired').length;
    const total = list.reduce((a, x) => a + x.closed_r, 0);
    return { closed, win_rate: closed ? ROUND(wins / closed, 3) : 0, total_r: ROUND(total, 2), expectancy_r: closed ? ROUND(total / closed, 2) : 0 };
  }

  function groupBy(list, key) {
    const m = {};
    list.forEach((x) => { (m[x[key]] = m[x[key]] || []).push(x); });
    const out = {};
    Object.keys(m).forEach((k) => { out[k] = agg(m[k]); });
    return out;
  }

  function logFor(range) {
    const since = sinceFor(range);
    const closed = buildLog().filter((x) => x.closed_at >= since);
    const active = liveSignals().filter((s) => s.status === 'active' || s.status === 'tp1');
    const wins = closed.filter((x) => x.closed_r > 0.05 && x.outcome !== 'expired');
    const losses = closed.filter((x) => x.closed_r < -0.05);
    const be = closed.length - wins.length - losses.length;
    const gw = wins.reduce((a, x) => a + x.closed_r, 0);
    const gl = Math.abs(losses.reduce((a, x) => a + x.closed_r, 0));
    const asc = closed.slice().reverse();
    let cum = 0, peak = 0, dd = 0;
    const equity = [[asc.length ? asc[0].closed_at - 3600 : since || LOAD, 0]];
    asc.forEach((x) => { cum += x.closed_r; peak = Math.max(peak, cum); dd = Math.min(dd, cum - peak); equity.push([x.closed_at, ROUND(cum, 2)]); });
    const a = agg(closed);
    return {
      stats: {
        closed: closed.length, active: active.length, wins: wins.length, losses: losses.length, breakeven: be, win_rate: a.win_rate,
        expectancy_r: a.expectancy_r, profit_factor: gl ? ROUND(gw / gl, 2) : (gw ? 99 : 0), total_r: a.total_r,
        avg_win_r: wins.length ? ROUND(gw / wins.length, 2) : 0, avg_loss_r: losses.length ? ROUND(-gl / losses.length, 2) : 0,
        max_dd_r: ROUND(dd, 2), since,
      },
      equity: closed.length ? equity : [],
      by_mode: groupBy(closed, 'mode'), by_category: groupBy(closed, 'category'), by_strategy: groupBy(closed, 'strategy'),
      rows: active.concat(closed).sort((x, y) => (y.closed_at || y.created_at) - (x.closed_at || x.created_at)).slice(0, 300),
    };
  }

  function csv(range) {
    const cols = ['id', 'symbol', 'mode', 'direction', 'grade', 'score', 'status', 'outcome', 'entry', 'stop', 'tp1', 'tp2', 'tp3', 'created_at', 'closed_at', 'closed_r'];
    const rows = logFor(range).rows;
    return [cols.join(',')].concat(rows.map((x) => cols.map((c) => (x[c] == null ? '' : String(x[c]).includes(',') ? '"' + x[c] + '"' : x[c])).join(','))).join('\n') + '\n';
  }

  /* ---------- routing ---------- */
  function state() {
    const sigs = liveSignals();
    const syms = (fn) => new Set(sigs.filter(fn).map((s) => s.symbol)).size;
    const now = Math.floor(Date.now() / 1000);
    const by = (key, vals) => { const o = {}; vals.forEach((v) => { o[v] = sigs.filter((s) => s[key] === v).length; }); return o; };
    return {
      server_time: now, data_source: DEMO ? 'demo' : 'mock', demo: DEMO, universe: U.length, last_scan: now - (now % 30), scan_seconds: 3.8,
      summary: { super: syms((s) => s.super), aligned: syms((s) => s.agree >= 2), a_plus: sigs.filter((s) => s.grade === 'A+').length, by_mode: by('mode', K.MODE_ORDER), by_category: by('category', K.CAT_ORDER) },
      signals: sigs.sort((a, b) => b.score - a.score), alerts_unread: unread,
    };
  }

  function chartResp(sym, mode) {
    const sp = SPEC[sym];
    if (!sp) return null;
    const ch = buildChart(sym, mode);
    const sigs = liveSignals().filter((s) => s.symbol === sym);
    const candles = ch.candles.map((c) => c.slice());
    const lp = livePrice(sym, ch.closes[ch.closes.length - 1]);
    const last = candles[candles.length - 1];
    last[4] = lp; last[2] = Math.max(last[2], lp); last[3] = Math.min(last[3], lp);
    return {
      symbol: sym, tf: K.MODES[mode].ltf, htf: K.MODES[mode].htf, digits: sp.d, unit: sp.u, unit_size: sp.us,
      candles, ema: ch.ema, levels: ch.levels, swings: ch.swings, zones: ch.zones,
      signal: sigs.find((s) => s.mode === mode) || null, other_signals: sigs.filter((s) => s.mode !== mode),
    };
  }

  function handle(path, params, init) {
    const method = ((init && init.method) || 'GET').toUpperCase();
    if (path === 'state') return { body: state() };
    if (path === 'health') return { body: { ok: true, version: '2.0.0-mock', uptime: Math.floor(Date.now() / 1000) - LOAD + 600, data_source: 'mock', demo: DEMO } };
    if (path === 'symbols') {
      const sigs = buildLive();
      return { body: U.map((u) => ({ symbol: u[0], name: u[1], category: u[2], price: livePrice(u[0], u[3]), change_pct: ROUND((rng(u[0] + 'chg')() - 0.5) * 2.4 + Math.sin(Date.now() / 30000 + hash(u[0])) * 0.05, 2), signals: sigs.filter((s) => s.symbol === u[0]).length, digits: u[4] })) };
    }
    if (path.startsWith('chart/')) {
      const sym = decodeURIComponent(path.slice(6)).toUpperCase();
      const body = chartResp(sym, K.MODES[params.get('mode')] ? params.get('mode') : 'day');
      return body ? { body } : { status: 404, body: { error: 'unknown symbol' } };
    }
    if (path === 'alerts/read' && method === 'POST') { unread = 0; return { body: { ok: true } }; }
    if (path === 'alerts') {
      const since = Number(params.get('since') || 0);
      return { body: { alerts: ALERTS.filter((a) => a.ts > since).slice(0, 100), server_time: Math.floor(Date.now() / 1000) } };
    }
    if (path === 'log') return { body: logFor(params.get('range') || '7d') };
    if (path === 'log.csv') return { text: csv(params.get('range') || 'all'), type: 'text/csv' };
    return { status: 404, body: { error: 'not found' } };
  }

  /* ---------- install ---------- */
  let installed = false;
  function install() {
    if (installed) return;
    installed = true;
    buildLive();
    seedAlerts();
    const realFetch = window.fetch.bind(window);
    window.fetch = async (input, init) => {
      const url = new URL(typeof input === 'string' ? input : input.url, location.href);
      const m = url.pathname.match(/\/api\/(.+)$/);
      if (!m) return realFetch(input, init);
      await new Promise((res) => setTimeout(res, 40 + Math.random() * 140));
      const out = handle(m[1], url.searchParams, init);
      const headers = { 'Content-Type': out.type || 'application/json' };
      return new Response(out.text != null ? out.text : JSON.stringify(out.body), { status: out.status || 200, headers });
    };
    const every = Number(QS.get('alerts') || 45) * 1000;
    if (every > 0) setTimeout(() => { fire(); setInterval(() => fire(), every); }, Math.min(every, 20000));
  }

  K.mock = { install, fire, csv, liveSignals, state };
})();
