/* Kool Money ATM - app core: state, polling, home screen, routing, toasts, alerts plumbing. */
(function () {
  'use strict';
  const K = window.KMA;
  const { $, $$, esc, ic, fmtPrice, clamp } = K;
  const st = K.settings;

  const S = (K.S = {
    state: null,
    fetchedAt: 0,
    mocked: false,
    err: null,
    flt: { super: false, aligned: !!st.aligned, aplus: false, now: false },
    unread: 0,
    alerts: [],
    seen: new Set(),
    alertsSince: 0,
    openOv: [],
    fallback: {},
    animateNext: true,
  });

  /* ======================================================================
     API
     ====================================================================== */
  K.api = async (path, opts) => {
    const ctl = new AbortController();
    const to = setTimeout(() => ctl.abort(), 12000);
    try {
      const res = await fetch('api/' + path, Object.assign({ cache: 'no-store', signal: ctl.signal }, opts || {}));
      if (!res.ok) throw new Error('HTTP ' + res.status);
      return await res.json();
    } finally {
      clearTimeout(to);
    }
  };

  function loadScript(src) {
    return new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = src;
      s.onload = resolve;
      s.onerror = () => reject(new Error('Could not load ' + src));
      document.head.appendChild(s);
    });
  }

  async function enableMock() {
    if (S.mocked) return;
    await loadScript('mock.js');
    K.mock.install();
    S.mocked = true;
  }

  async function fetchState() {
    const data = await K.api('state?mode=all&category=all&aligned=0&sort=score');
    if (!data || !Array.isArray(data.signals)) throw new Error('Unexpected /api/state payload');
    return data;
  }

  async function refreshState(first) {
    try {
      const data = await fetchState();
      S.state = data;
      S.fetchedAt = Date.now();
      S.err = null;
      S.unread = data.alerts_unread | 0;
      renderBanner();
      renderAll();
      if (K.views.detail && K.views.detail.onState) K.views.detail.onState();
    } catch (e) {
      if (first) throw e;
      S.err = e;
      renderBanner();
    }
  }

  /* ======================================================================
     Filtering / sorting
     ====================================================================== */
  function baseSignals() {
    if (!S.state) return [];
    const minRank = K.gradeRank(st.minGrade);
    return S.state.signals.filter((s) => K.gradeRank(s.grade) <= minRank && (!st.hideSetups || s.status !== 'setup'));
  }

  function passes(s, skip) {
    if (skip !== 'mode' && st.mode !== 'all' && s.mode !== st.mode) return false;
    if (skip !== 'cat' && st.cat !== 'all' && s.category !== st.cat) return false;
    if (S.flt.super && !s.super) return false;
    if (S.flt.aligned && !(s.agree >= 2)) return false;
    if (S.flt.aplus && s.grade !== 'A+') return false;
    if (S.flt.now && s.status !== 'now') return false;
    return true;
  }

  const SORTS = {
    score: (a, b) => b.score - a.score || (b.rr || 0) - (a.rr || 0),
    new: (a, b) => (b.created_at || 0) - (a.created_at || 0),
    rr: (a, b) => (b.rr || 0) - (a.rr || 0) || b.score - a.score,
  };

  function visibleSignals() {
    return baseSignals().filter((s) => passes(s)).sort(SORTS[st.sort] || SORTS.score);
  }

  function filtersActive() {
    return st.mode !== 'all' || st.cat !== 'all' || Object.values(S.flt).some(Boolean);
  }

  /* ======================================================================
     Hero
     ====================================================================== */
  function scanAge() {
    const d = S.state;
    if (!d) return null;
    const drift = (Date.now() - S.fetchedAt) / 1000;
    return Math.max(0, (d.server_time - (d.last_scan || d.server_time)) + drift);
  }

  function renderStatus() {
    const d = S.state;
    const el = $('#status-row');
    if (!d) { el.innerHTML = '<span class="pill pill-wait"><i class="dot"></i>Connecting...</span>'; return; }
    const age = scanAge();
    const stale = age > 240;
    let h = '';
    if (stale) h += `<span class="pill pill-stale"><i class="dot"></i>STALE &middot; ${esc(String(d.data_source || '').toUpperCase())}</span>`;
    else h += `<span class="pill pill-live"><i class="dot"></i>LIVE &middot; ${esc(String(d.data_source || '').toUpperCase())}</span>`;
    if (d.demo) h += '<span class="pill pill-demo" title="Synthetic prices - not real market data">DEMO DATA</span>';
    if (S.mocked) h += '<span class="pill pill-mock" title="Built-in mock data - backend not connected">MOCK DATA</span>';
    h += `<span class="status-meta"><span id="scan-age">${scanText()}</span></span>`;
    el.innerHTML = h;
  }

  function scanText() {
    const d = S.state;
    if (!d) return '';
    const age = scanAge();
    return `scanned ${K.ago(Date.now() / 1000 - age)} &middot; ${d.universe || 0} symbols`;
  }

  function tileCounts() {
    const base = baseSignals();
    const syms = (fn) => new Set(base.filter(fn).map((s) => s.symbol)).size;
    return {
      super: syms((s) => s.super),
      aligned: syms((s) => s.agree >= 2),
      aplus: base.filter((s) => s.grade === 'A+').length,
      now: base.filter((s) => s.status === 'now').length,
    };
  }

  function renderTiles() {
    const c = S.state ? tileCounts() : null;
    const defs = [
      ['super', 'flame', 'Super', '3+ modes agree', 'tile-super'],
      ['aligned', 'layers', 'Aligned', '2+ modes agree', 'tile-aligned'],
      ['aplus', 'target', 'A+ setups', 'top grade', 'tile-aplus'],
      ['now', 'bolt', 'Signals now', 'act on these', 'tile-now'],
    ];
    $('#tiles').innerHTML = defs.map(([k, icon, label, sub, cls]) => `
      <button class="tile ${cls}" data-flt="${k}" aria-pressed="${S.flt[k]}" aria-label="${label}: ${c ? c[k] : 'loading'}. Tap to filter.">
        <span class="t-ic">${ic(icon)}</span>
        <span class="t-num ${c ? '' : 'sk'}">${c ? c[k] : '&nbsp;&nbsp;'}</span>
        <span class="t-lbl">${label}</span>
        <span class="t-sub">${sub}</span>
      </button>`).join('');
  }

  function renderBadge() {
    const b = $('#badge-alerts');
    b.hidden = !(S.unread > 0);
    b.textContent = S.unread > 99 ? '99+' : S.unread;
  }

  function renderBanner() {
    const b = $('#banner');
    if (S.err) {
      const ago = S.fetchedAt ? ` Showing data from ${K.ago(S.fetchedAt / 1000)}.` : '';
      b.className = 'banner err';
      b.innerHTML = `${ic('warn')}<span>Can't reach the server.${ago} Retrying...</span><button class="btn-mini" data-action="retry">Retry now</button>`;
      b.hidden = false;
    } else if (S.mocked) {
      b.className = 'banner info';
      b.innerHTML = `${ic('info')}<span>${S.mockAuto ? 'Backend not found - ' : ''}<strong>MOCK DATA</strong> mode. Nothing here is real.</span>`;
      b.hidden = false;
    } else {
      b.hidden = true;
    }
  }

  /* ======================================================================
     Mode tabs / category chips / controls
     ====================================================================== */
  function keepFocus(container, fn) {
    const a = document.activeElement;
    const key = a && container.contains(a) ? a.getAttribute('data-key') : null;
    fn();
    if (key) { const n = container.querySelector(`[data-key="${key}"]`); if (n) n.focus({ preventScroll: true }); }
  }

  function renderModes() {
    const base = baseSignals().filter((s) => passes(s, 'mode'));
    const counts = { all: base.length };
    K.MODE_ORDER.forEach((m) => { counts[m] = base.filter((s) => s.mode === m).length; });
    const host = $('#modetabs');
    keepFocus(host, () => {
      host.innerHTML = ['all'].concat(K.MODE_ORDER).map((m) => {
        const meta = m === 'all' ? { label: 'All', color: 'var(--ac1)' } : K.MODES[m];
        const on = st.mode === m;
        return `<button role="tab" class="mtab ${on ? 'on' : ''}" data-mode="${m}" data-key="m-${m}" aria-selected="${on}" style="--mc:${meta.color}">
          <i class="mdot"></i><span>${meta.label}</span><b class="cnt ${S.state ? '' : 'sk'}">${S.state ? counts[m] : ''}</b></button>`;
      }).join('');
    });
    const desc = $('#modedesc');
    if (st.mode === 'all') desc.innerHTML = `<i class="mdot" style="--mc:var(--ac1)"></i><span><strong>All modes</strong> &middot; every timeframe, strongest ideas first</span>`;
    else {
      const m = K.MODES[st.mode];
      desc.innerHTML = `<i class="mdot" style="--mc:${m.color}"></i><span><strong style="color:${m.color}">${m.label}</strong> &middot; ${esc(m.desc)}</span>`;
    }
  }

  function renderCats() {
    const base = baseSignals().filter((s) => passes(s, 'cat'));
    const counts = { all: base.length };
    K.CAT_ORDER.forEach((c) => { counts[c] = base.filter((s) => s.category === c).length; });
    const host = $('#catchips');
    keepFocus(host, () => {
      host.innerHTML = ['all'].concat(K.CAT_ORDER).map((c) => {
        const meta = c === 'all' ? { label: 'All', color: 'var(--ac1)', icon: 'all' } : K.CATS[c];
        const on = st.cat === c;
        return `<button class="cchip ${on ? 'on' : ''}" data-cat="${c}" data-key="c-${c}" aria-pressed="${on}" style="--cc:${meta.color}">
          ${ic(meta.icon)}<span>${meta.label}</span><b class="cnt ${S.state ? '' : 'sk'}">${S.state ? counts[c] : ''}</b></button>`;
      }).join('');
    });
  }

  function renderCtrl() {
    $('#ctrlrow').innerHTML = `
      <button class="tgl" data-action="toggle-aligned" aria-pressed="${S.flt.aligned}">${ic('layers')}<span>Aligned only</span></button>
      <button class="tgl" data-action="toggle-group" aria-pressed="${st.group}">${ic('indices')}<span>Group by category</span></button>`;
  }

  function sortHTML() {
    return `<label class="sortsel"><span class="sr">Sort by</span>
        <select id="sortsel" aria-label="Sort signals">
          <option value="score" ${st.sort === 'score' ? 'selected' : ''}>Strongest first</option>
          <option value="new" ${st.sort === 'new' ? 'selected' : ''}>Newest first</option>
          <option value="rr" ${st.sort === 'rr' ? 'selected' : ''}>Best R:R</option>
        </select>${ic('chev', 'sel-chev')}</label>`;
  }

  /* ======================================================================
     Signal cards
     ====================================================================== */
  function modeDots(s) {
    const agreeing = new Set(s.agree_modes || []);
    return K.MODE_ORDER.map((m) => `<i class="md ${agreeing.has(m) ? 'on' : ''}" style="--mc:${K.MODES[m].color}" title="${K.MODES[m].label}${agreeing.has(m) ? ' agrees' : ''}"></i>`).join('');
  }

  function ladderHTML(s) {
    const far = s.tp3 != null ? s.tp3 : s.tp2 != null ? s.tp2 : s.tp1;
    const span = far - s.stop;
    if (!span || s.entry == null) return '';
    const raw = (p) => (p - s.stop) / span;
    const pos = (p) => 3 + 94 * clamp(raw(p), 0, 1);
    const pe = pos(s.entry);
    const pp = pos(s.price);
    const rawP = raw(s.price);
    const out = rawP < 0 ? 'out-l' : rawP > 1 ? 'out-r' : '';
    const winning = (s.direction === 'BUY' ? s.price >= s.entry : s.price <= s.entry);
    const progL = Math.min(pe, pp), progW = Math.abs(pp - pe);
    const ticks = [['stop', 'SL', s.stop], ['entry', 'E', s.entry], ['tp1', 'T1', s.tp1], ['tp2', 'T2', s.tp2], ['tp3', 'T3', s.tp3]]
      .filter((t) => t[2] != null)
      .map(([k, lbl, v]) => {
        let hit = false;
        if (k === 'entry') hit = s.status !== 'setup';
        else if (k === 'stop') hit = raw(s.price) <= 0;
        else hit = raw(s.price) >= raw(v) || (s.status === 'tp1' && k === 'tp1');
        return `<i class="tick ${k} ${hit ? 'hit' : ''}" style="left:${pos(v).toFixed(2)}%"><em>${lbl}</em></i>`;
      }).join('');
    return `<div class="ladder ${out} ${s.status}" aria-hidden="true">
      <div class="lad-track">
        <div class="lad-risk" style="left:3%;width:${(pe - 3).toFixed(2)}%"></div>
        <div class="lad-reward" style="left:${pe.toFixed(2)}%;width:${(97 - pe).toFixed(2)}%"></div>
        ${s.status !== 'setup' ? `<div class="lad-prog ${winning ? 'win' : 'lose'}" style="left:${progL.toFixed(2)}%;width:${progW.toFixed(2)}%"></div>` : ''}
        ${ticks}
        <div class="lad-px" style="left:${pp.toFixed(2)}%"><i></i></div>
      </div>
      <div class="lad-lbl" style="left:${clamp(pp, 11, 89).toFixed(2)}%"><span>${fmtPrice(s.price, s.digits)}</span></div>
    </div>`;
  }

  K.statusChip = (s) => {
    const m = K.STATUS[s.status] || { label: String(s.status).toUpperCase() };
    return `<span class="schip st-${esc(s.status)}">${s.status === 'now' ? '<i class="pulse"></i>' : s.status === 'tp1' ? ic('check') : ''}${m.label}</span>`;
  };

  K.gradeBadge = (g, big) => `<span class="grade g-${K.gradeKey(g)} ${big ? 'big' : ''}" aria-label="Grade ${esc(g)}">${esc(g)}</span>`;

  K.ringHTML = (score, grade, size) => `<div class="ring g-${K.gradeKey(grade)}" style="--p:${clamp(score, 0, 100)};${size ? '--sz:' + size + 'px' : ''}" role="img" aria-label="Score ${score} out of 100"><span>${Math.round(score)}</span></div>`;

  K.lotLine = (s) => {
    const lot = K.calcLots(s, st.balance, st.riskPct);
    if (!lot) return '';
    return `<span class="lot ${lot.forced ? 'warn' : ''}"><b>${lot.lots.toFixed(lot.dec)}</b> lots <span class="sep">&middot;</span> ${K.fmtMoney(lot.risk)} at risk${lot.forced ? ' (min lot)' : ''}</span>`;
  };

  function cardHTML(s, idx) {
    const cat = K.CATS[s.category] || K.CATS.forex;
    const mode = K.MODES[s.mode] || K.MODES.day;
    const buy = s.direction === 'BUY';
    const reasons = K.topReasons(s, 3).map((r) => `<span class="rchip" style="--kc:${K.KIND_COLORS[r.kind] || '#8fa0d0'}">${esc(r.tag)}</span>`).join('');
    const pnl = (s.status === 'active' || s.status === 'tp1') && s.pnl_r != null ? `<span class="pnl ${s.pnl_r >= 0 ? 'pos' : 'neg'}">${K.fmtR(s.pnl_r, 1)}</span>` : '';
    const agreeChip = s.agree >= 2 && !s.super ? `<span class="agree-chip"><span class="dots">${modeDots(s)}</span>${s.agree} modes agree</span>` : '';
    return `<article class="card ${buy ? 'buy' : 'sell'} ${s.super ? 'super' : ''} gr-${K.gradeKey(s.grade)}" tabindex="0" role="button"
        data-open-sig="1" data-symbol="${esc(s.symbol)}" data-mode="${esc(s.mode)}"
        aria-label="${esc(s.symbol)} ${s.direction}, ${esc(s.status)}, grade ${esc(s.grade)}, score ${s.score}. Open details."
        style="--cat:${cat.color};--mc:${mode.color};--i:${Math.min(idx, 14)}">
      ${s.super ? `<div class="super-banner">${ic('flame')}<b>SUPER TRADE</b><span class="sb-agree">${s.agree} modes agree</span><span class="dots">${modeDots(s)}</span></div>` : ''}
      <div class="card-body">
        <div class="c-top">
          <span class="c-cat" title="${cat.label}">${ic(cat.icon)}</span>
          <div class="c-id"><h3>${esc(s.symbol)}</h3><p>${esc(s.name)}</p></div>
          ${K.ringHTML(s.score, s.grade)}
        </div>
        <div class="c-chips">
          <span class="dir ${buy ? 'buy' : 'sell'}">${ic(buy ? 'up' : 'down')}${s.direction}</span>
          ${K.statusChip(s)}
          ${K.gradeBadge(s.grade)}
          <span class="mchip" style="--mc:${mode.color}"><i></i>${mode.label}</span>
          ${agreeChip}
        </div>
        <p class="c-strat">${esc(s.strategy_label || s.strategy)}${s.round_level && s.round_level.tier >= 2 ? ` <span class="rl t${s.round_level.tier}">@ ${esc(s.round_level.label)}</span>` : ''}</p>
        ${ladderHTML(s)}
        <dl class="nums">
          <div class="n-sl"><dt>SL</dt><dd>${fmtPrice(s.stop, s.digits)}</dd></div>
          <div class="n-en"><dt>Entry</dt><dd>${fmtPrice(s.entry, s.digits)}</dd></div>
          <div class="n-t1"><dt>TP1</dt><dd>${fmtPrice(s.tp1, s.digits)}</dd></div>
          <div class="n-t2"><dt>TP2</dt><dd>${fmtPrice(s.tp2, s.digits)}</dd></div>
          <div class="n-t3"><dt>TP3</dt><dd>${fmtPrice(s.tp3, s.digits)}</dd></div>
        </dl>
        <div class="c-meta">
          <span class="rr"><b>${s.rr != null ? Number(s.rr).toFixed(1) : '-'}</b> R:R</span>
          <span class="risk">risk ${K.fmtUnits(s.risk_units, s.unit)}</span>
          ${pnl}
          <span class="grow"></span>
          ${K.lotLine(s)}
        </div>
        <div class="c-reasons">${reasons}</div>
      </div>
    </article>`;
  }

  function skeletonHTML() {
    return Array.from({ length: 4 }, () => '<div class="card skel"><div class="sk-line w40"></div><div class="sk-line w70"></div><div class="sk-bar"></div><div class="sk-line w90"></div><div class="sk-line w60"></div></div>').join('');
  }

  let lastListHTML = '';
  function renderList() {
    const host = $('#list');
    const head = $('#listhead');
    if (!S.state) {
      host.innerHTML = `<div class="cards">${skeletonHTML()}</div>`;
      head.innerHTML = '';
      return;
    }
    const sigs = visibleSignals();
    const syms = new Set(sigs.map((s) => s.symbol)).size;
    let html;
    if (!sigs.length) {
      const hiddenByGrade = S.state.signals.length - baseSignals().length;
      const quiet = !S.state.signals.length;
      html = `<div class="empty">
        <div class="empty-art">${ic(quiet ? 'clock' : 'search')}</div>
        <h3>${quiet ? 'The scanner is quiet' : 'Nothing matches these filters'}</h3>
        <p>${quiet ? 'No open setups right now. New ideas appear as soon as the market lines up - keep the app open and you will get an alert.' : 'Try another mode or category, or clear your filters.'}</p>
        ${hiddenByGrade > 0 ? `<p class="hint">${hiddenByGrade} lower-grade or setup-stage idea${hiddenByGrade > 1 ? 's are' : ' is'} hidden by your Settings.</p>` : ''}
        ${filtersActive() ? '<button class="btn" data-action="clear-filters">Clear filters</button>' : ''}
      </div>`;
    } else if (st.group) {
      html = K.CAT_ORDER.map((c) => {
        const items = sigs.filter((s) => s.category === c);
        if (!items.length) return '';
        const meta = K.CATS[c];
        return `<section class="grp" style="--cc:${meta.color}"><h3 class="grp-h">${ic(meta.icon)}<span>${meta.label}</span><b>${items.length}</b></h3>
          <div class="cards">${items.map(cardHTML).join('')}</div></section>`;
      }).join('');
    } else {
      html = `<div class="cards">${sigs.map(cardHTML).join('')}</div>`;
    }
    const hadSel = document.activeElement && document.activeElement.id === 'sortsel';
    head.innerHTML = `<span class="lh-count"><b>${sigs.length}</b> signal${sigs.length === 1 ? '' : 's'} &middot; ${syms} symbol${syms === 1 ? '' : 's'}${filtersActive() ? ' <button class="linkbtn" data-action="clear-filters">Clear</button>' : ''}</span>${sortHTML()}`;
    if (hadSel) $('#sortsel').focus();
    if (html !== lastListHTML) {
      host.classList.toggle('animate', S.animateNext);
      host.innerHTML = html;
      lastListHTML = html;
      S.animateNext = false;
    }
  }

  function renderAll() {
    renderStatus();
    renderTiles();
    renderModes();
    renderCats();
    renderList();
    renderBadge();
    renderFoot();
  }

  function renderFilterUI() {
    renderTiles();
    renderModes();
    renderCats();
    $$('#ctrlrow .tgl').forEach((b) => {
      if (b.dataset.action === 'toggle-aligned') b.setAttribute('aria-pressed', S.flt.aligned);
      if (b.dataset.action === 'toggle-group') b.setAttribute('aria-pressed', st.group);
    });
    S.animateNext = true;
    renderList();
  }

  function renderFoot() {
    const d = S.state;
    $('#foot-meta').textContent = d ? `Data: ${d.data_source}${d.demo ? ' (demo)' : ''}${S.mocked ? ' (mock)' : ''} - scan took ${d.scan_seconds != null ? d.scan_seconds + 's' : 'n/a'}` : '';
  }

  K.ladderHTML = ladderHTML;
  K.refreshHome = () => { lastListHTML = ''; renderAll(); };

  /* ======================================================================
     Help
     ====================================================================== */
  function renderHelp() {
    $('#help-body').innerHTML = `
      <h4>Grades</h4>
      <ul class="hl">
        <li>${K.gradeBadge('A+')} <span><b>80+</b> - rare, most of the checklist lines up. Gold glow.</span></li>
        <li>${K.gradeBadge('A')} <span><b>73-79</b> - strong setup.</span></li>
        <li>${K.gradeBadge('B')} <span><b>67-72</b> - decent; wants a clean entry.</span></li>
        <li>${K.gradeBadge('C')} <span><b>under 67</b> - not published by the engine.</span></li>
      </ul>
      <h4>Status</h4>
      <ul class="hl">
        <li><span class="schip st-setup">SETUP</span><span>Zone found - waiting for the trigger. Do not enter yet.</span></li>
        <li><span class="schip st-now"><i class="pulse"></i>NOW</span><span>Trigger fired - the entry is actionable.</span></li>
        <li><span class="schip st-active">ACTIVE</span><span>The idea is running (journaled in the log).</span></li>
        <li><span class="schip st-tp1">${ic('check')}TP1 HIT</span><span>First target hit - stop is at breakeven and keeps trailing.</span></li>
      </ul>
      <h4>Round numbers</h4>
      <p>Price loves whole numbers. <b class="gold">Tier 3</b> levels (thick gold dashed) are the big figures like 1.0800 or 50,000; <b class="gold">tier 2</b> are the halves (thinner); <b class="gold">tier 1</b> are faint minor steps. <b class="violet">Prime</b> levels (violet dots) are an experiment: grid points whose index is a prime number. They add at most 3 points of 100 to a score and have no proven edge.</p>
      <h4>Super trade</h4>
      <p>${ic('flame', 'inl fire')} A super trade means <b>3 or more modes</b> (say Scalp, Day and Intraday) agree on the same direction for the same symbol. The dots show which modes agree. It is the closest thing to a green light - still not a guarantee.</p>
      <h4>Reading the card</h4>
      <p>The ladder runs <b class="red">stop</b> &rarr; entry &rarr; <b class="grn">TP1 / TP2 / TP3</b>; the glowing dot is the current price. <b>R:R</b> is reward-to-risk to TP2. <b>Lots</b> are sized from your balance and risk % in Settings.</p>
      <h4>How trades are managed</h4>
      <p>TP1-TP3 are <b>milestones, not exits</b>. The stop goes to breakeven at TP1 and then trails 3x ATR behind price, so winners can run. Expect a low win rate (roughly 25-30% in the backtest) with winners several times the size of losers. No system wins every trade; the Log tab shows how this one actually does.</p>`;
  }

  /* ======================================================================
     Overlay routing
     ====================================================================== */
  const OV = { alerts: 'ov-alerts', symbols: 'ov-symbols', log: 'ov-log', settings: 'ov-settings', detail: 'ov-detail' };
  const openers = {};
  const closeTimers = {};

  function isOpen(name) { return S.openOv.includes(name); }

  function showOverlay(name, args) {
    const el = $('#' + OV[name]);
    clearTimeout(closeTimers[name]);
    const wasOpen = isOpen(name);
    if (!wasOpen) {
      openers[name] = document.activeElement;
      S.openOv.push(name);
      el.hidden = false;
      el.style.zIndex = String(60 + S.openOv.length * 2);
      void el.offsetWidth;
      el.classList.add('open');
      document.documentElement.classList.add('ov-open');
      const sheet = $('.sheet', el);
      sheet.setAttribute('tabindex', '-1');
      setTimeout(() => sheet.focus({ preventScroll: true }), 60);
    }
    const v = K.views[name];
    if (v && v.open && (!wasOpen || name === 'detail')) v.open(args || [], wasOpen);
  }

  function hideOverlay(name) {
    if (!isOpen(name)) return;
    const el = $('#' + OV[name]);
    S.openOv = S.openOv.filter((n) => n !== name);
    el.classList.remove('open');
    const v = K.views[name];
    if (v && v.close) v.close();
    closeTimers[name] = setTimeout(() => { el.hidden = true; el.style.transform = ''; }, 320);
    if (!S.openOv.length) document.documentElement.classList.remove('ov-open');
    const o = openers[name];
    if (o && document.contains(o) && o.focus) o.focus({ preventScroll: true });
  }

  function route() {
    const parts = location.hash.replace(/^#\/?/, '').split('/').filter(Boolean).map(decodeURIComponent);
    const name = OV[parts[0]] ? parts[0] : null;
    Object.keys(OV).forEach((n) => {
      if (n === name) return;
      if (name === 'detail' && n !== 'detail') return;
      hideOverlay(n);
    });
    if (name) showOverlay(name, parts.slice(1));
  }

  K.go = (name, args, opts) => {
    const hash = '#/' + [name].concat((args || []).map(encodeURIComponent)).join('/');
    const depth = ((history.state && history.state.kma) || 0) + 1;
    if (opts && opts.replace) history.replaceState({ kma: depth - 1 }, '', hash);
    else history.pushState({ kma: depth }, '', hash);
    route();
  };

  K.closeTop = () => {
    const top = S.openOv[S.openOv.length - 1];
    if (!top) return;
    if (history.state && history.state.kma > 0) history.back();
    else {
      history.replaceState({ kma: 0 }, '', location.pathname + location.search);
      route();
    }
  };

  K.openDetail = (symbol, mode, fallbackSig) => {
    if (fallbackSig) S.fallback[symbol + ':' + mode] = fallbackSig;
    K.go('detail', [symbol, mode]);
  };

  K.openSymbol = (symbol) => {
    const open = (S.state ? S.state.signals : []).filter((s) => s.symbol === symbol).sort((a, b) => b.score - a.score);
    const mode = open.length ? open[0].mode : (st.mode !== 'all' ? st.mode : 'day');
    K.openDetail(symbol, mode);
  };

  /* ======================================================================
     Toasts, sound, vibration, notifications
     ====================================================================== */
  let audioCtx = null;
  function ensureAudio() {
    if (!audioCtx) {
      const C = window.AudioContext || window.webkitAudioContext;
      if (C) { try { audioCtx = new C(); } catch (e) { audioCtx = null; } }
    }
    if (audioCtx && audioCtx.state === 'suspended') audioCtx.resume();
  }

  K.beep = (kind) => {
    ensureAudio();
    if (!audioCtx) return;
    const notes = kind === 'super' ? [659, 880, 1175, 1568] : kind === 'sl' ? [440, 330] : [784, 1046];
    const t0 = audioCtx.currentTime + 0.01;
    notes.forEach((f, i) => {
      const o = audioCtx.createOscillator();
      const g = audioCtx.createGain();
      o.type = kind === 'super' ? 'triangle' : 'sine';
      o.frequency.value = f;
      const t = t0 + i * 0.11;
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(0.18, t + 0.015);
      g.gain.exponentialRampToValueAtTime(0.0001, t + 0.2);
      o.connect(g).connect(audioCtx.destination);
      o.start(t);
      o.stop(t + 0.22);
    });
  };

  const ALERT_META = {
    super: { icon: 'flame', cls: 'super', label: 'Super trade' },
    new: { icon: 'bolt', cls: 'new', label: 'New idea' },
    tp1: { icon: 'check', cls: 'win', label: 'TP1 hit' },
    tp2: { icon: 'check', cls: 'win', label: 'TP2 hit' },
    tp3: { icon: 'check', cls: 'win', label: 'TP3 hit' },
    sl: { icon: 'close', cls: 'loss', label: 'Stopped out' },
    be: { icon: 'flag', cls: 'be', label: 'Breakeven' },
    expired: { icon: 'clock', cls: 'be', label: 'Expired' },
  };
  K.ALERT_META = ALERT_META;

  K.toast = (o) => {
    const host = $('#toasts');
    const el = document.createElement('div');
    el.className = 'toast ' + (o.cls || '');
    el.innerHTML = `<span class="t-ic">${ic(o.icon || 'bell')}</span>
      <div class="t-tx"><b>${esc(o.title)}</b>${o.body ? `<span>${esc(o.body)}</span>` : ''}</div>
      <button class="t-x" aria-label="Dismiss notification">${ic('close')}</button>`;
    const kill = () => { el.classList.add('out'); setTimeout(() => el.remove(), 280); };
    el.addEventListener('click', (e) => {
      if (e.target.closest('.t-x')) { kill(); return; }
      kill();
      if (o.onClick) o.onClick();
    });
    host.prepend(el);
    while (host.children.length > 4) host.lastElementChild.remove();
    setTimeout(kill, o.ms || 6500);
  };

  async function systemNotify(a, force) {
    if (!('Notification' in window) || Notification.permission !== 'granted') return;
    if (!force && !(st.notify && document.hidden)) return;
    const opts = {
      body: a.body || '', tag: 'kma-' + a.id, icon: 'icon-192.png', badge: 'icon-192.png',
      data: { symbol: a.symbol, mode: a.mode }, renotify: false,
    };
    if (a.type === 'super') opts.vibrate = [120, 60, 120, 60, 240];
    try {
      const reg = 'serviceWorker' in navigator ? await navigator.serviceWorker.getRegistration() : null;
      if (reg && reg.showNotification) { await reg.showNotification(a.title, opts); return; }
    } catch (e) { /* fall through */ }
    try { new Notification(a.title, opts); } catch (e) { /* unsupported */ }
  }
  K.systemNotify = systemNotify;

  function onNewAlert(a) {
    const meta = ALERT_META[a.type] || ALERT_META.new;
    const isSuper = a.type === 'super';
    K.toast({
      title: a.title, body: a.body, icon: meta.icon, cls: isSuper ? 'super' : meta.cls, ms: isSuper ? 9500 : 6500,
      onClick: () => (a.symbol && a.mode ? K.openDetail(a.symbol, a.mode) : K.go('alerts')),
    });
    if (st.sound) K.beep(isSuper ? 'super' : a.type === 'sl' ? 'sl' : 'new');
    if (isSuper && st.vibrate && navigator.vibrate) navigator.vibrate([120, 70, 120, 70, 260]);
    systemNotify(a, false);
  }

  /* ======================================================================
     Alerts polling
     ====================================================================== */
  async function initAlerts() {
    try {
      const r = await K.api('alerts');
      S.alerts = r.alerts || [];
      S.alerts.forEach((a) => S.seen.add(a.id));
      const maxTs = S.alerts.reduce((m, a) => Math.max(m, a.ts), 0);
      S.alertsSince = Math.max(maxTs, (r.server_time || 0) - 1) || Math.floor(Date.now() / 1000);
    } catch (e) {
      S.alertsSince = Math.floor(Date.now() / 1000);
    }
  }

  async function pollAlerts() {
    if (!S.state) return;
    try {
      const r = await K.api('alerts?since=' + Math.max(0, S.alertsSince - 1));
      const fresh = (r.alerts || []).filter((a) => !S.seen.has(a.id)).sort((a, b) => a.id - b.id);
      fresh.forEach((a) => {
        S.seen.add(a.id);
        S.alertsSince = Math.max(S.alertsSince, a.ts);
        S.alerts.unshift(a);
      });
      if (fresh.length) {
        if (!isOpen('alerts')) S.unread += fresh.length;
        renderBadge();
        fresh.forEach(onNewAlert);
        if (isOpen('alerts') && K.views.alerts.render) K.views.alerts.render();
        refreshState();
      }
    } catch (e) { /* the state poller owns error display */ }
  }

  K.markAlertsRead = async () => {
    S.unread = 0;
    renderBadge();
    try { await K.api('alerts/read', { method: 'POST' }); } catch (e) { /* ignore */ }
  };

  /* ======================================================================
     Settings plumbing shared with views
     ====================================================================== */
  K.applyAccent = () => { document.documentElement.dataset.accent = st.accent; };
  K.onSettingsChanged = () => {
    K.saveSettings();
    K.refreshHome();
  };

  /* ======================================================================
     Events
     ====================================================================== */
  function setFlt(k) {
    S.flt[k] = !S.flt[k];
    if (k === 'aligned') { st.aligned = S.flt.aligned; K.saveSettings(); }
    renderFilterUI();
  }

  function bindEvents() {
    document.addEventListener('click', (e) => {
      const t = e.target;
      const open = t.closest('[data-open]');
      if (open) { K.go(open.dataset.open); return; }
      const flt = t.closest('[data-flt]');
      if (flt) { setFlt(flt.dataset.flt); return; }
      const mt = t.closest('.mtab');
      if (mt) {
        st.mode = mt.dataset.mode; K.saveSettings(); renderFilterUI();
        const n = $('.mtab.on'); if (n && n.scrollIntoView) n.scrollIntoView({ inline: 'center', block: 'nearest', behavior: 'smooth' });
        return;
      }
      const cc = t.closest('.cchip');
      if (cc) { st.cat = cc.dataset.cat; K.saveSettings(); renderFilterUI(); return; }
      const card = t.closest('[data-open-sig]');
      if (card) { K.openDetail(card.dataset.symbol, card.dataset.mode); return; }
      const act = t.closest('[data-action]');
      if (!act) return;
      switch (act.dataset.action) {
        case 'close': K.closeTop(); break;
        case 'toggle-aligned': setFlt('aligned'); break;
        case 'toggle-group': st.group = !st.group; K.saveSettings(); renderFilterUI(); break;
        case 'clear-filters':
          st.mode = 'all'; st.cat = 'all';
          Object.keys(S.flt).forEach((k) => { S.flt[k] = false; });
          st.aligned = false; K.saveSettings(); renderFilterUI();
          break;
        case 'retry': refreshState(); break;
        default: break;
      }
    });

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && S.openOv.length) { K.closeTop(); return; }
      if ((e.key === 'Enter' || e.key === ' ') && e.target.matches && e.target.matches('[data-open-sig]')) {
        e.preventDefault();
        K.openDetail(e.target.dataset.symbol, e.target.dataset.mode);
      }
    });

    document.addEventListener('change', (e) => {
      if (e.target.id === 'sortsel') { st.sort = e.target.value; K.saveSettings(); renderFilterUI(); }
    });

    window.addEventListener('popstate', route);
    window.addEventListener('hashchange', route);
    document.addEventListener('pointerdown', () => { if (st.sound) ensureAudio(); }, { passive: true });
    document.addEventListener('visibilitychange', () => { if (!document.hidden) { refreshState(); pollAlerts(); } });

    /* swipe-down to dismiss bottom sheets */
    $$('.sheet:not(.full) .sheet-head').forEach((head) => {
      let y0 = null, dy = 0, el = null;
      head.addEventListener('pointerdown', (e) => {
        if (e.target.closest('button')) return;
        y0 = e.clientY; dy = 0; el = head.closest('.sheet');
        head.setPointerCapture(e.pointerId);
      });
      head.addEventListener('pointermove', (e) => {
        if (y0 == null) return;
        dy = Math.max(0, e.clientY - y0);
        el.style.transition = 'none';
        el.style.transform = `translateY(${dy}px)`;
      });
      const end = () => {
        if (y0 == null) return;
        el.style.transition = '';
        y0 = null;
        if (dy > 110) K.closeTop(); else el.style.transform = '';
        dy = 0;
      };
      head.addEventListener('pointerup', end);
      head.addEventListener('pointercancel', end);
    });

    /* pull to refresh */
    let py = null, pull = 0;
    const ptr = $('#ptr');
    window.addEventListener('touchstart', (e) => { py = window.scrollY <= 0 && !S.openOv.length ? e.touches[0].clientY : null; pull = 0; }, { passive: true });
    window.addEventListener('touchmove', (e) => {
      if (py == null) return;
      pull = Math.max(0, e.touches[0].clientY - py);
      if (pull > 0) { ptr.style.transform = `translateY(${Math.min(pull, 110) * 0.6}px)`; ptr.style.opacity = String(Math.min(1, pull / 90)); }
    }, { passive: true });
    window.addEventListener('touchend', () => {
      if (py == null) return;
      if (pull > 95) { ptr.classList.add('spin'); refreshState().finally(() => setTimeout(() => ptr.classList.remove('spin'), 500)); }
      ptr.style.transform = ''; ptr.style.opacity = '';
      py = null; pull = 0;
    });
  }

  /* ======================================================================
     Boot
     ====================================================================== */
  function registerSW() {
    if ('serviceWorker' in navigator && location.protocol !== 'file:') {
      navigator.serviceWorker.register('sw.js').catch(() => { /* offline shell is optional */ });
      navigator.serviceWorker.addEventListener('message', (e) => {
        if (e.data && e.data.type === 'open' && e.data.symbol) K.openDetail(e.data.symbol, e.data.mode || 'day');
      });
    }
  }

  async function boot() {
    K.applyAccent();
    renderCtrl();
    renderHelp();
    renderTiles();
    renderModes();
    renderCats();
    renderList();
    renderStatus();
    bindEvents();
    if ('IntersectionObserver' in window) {
      new IntersectionObserver((en) => $('#modebar').classList.toggle('stuck', !en[0].isIntersecting)).observe($('#sentinel'));
    }

    const qs = new URLSearchParams(location.search);
    if (qs.get('mock') === '1') await enableMock();
    try {
      await refreshState(true);
    } catch (e) {
      if (!S.mocked) {
        try { S.mockAuto = true; await enableMock(); await refreshState(true); } catch (e2) { S.err = e2; renderBanner(); }
      } else { S.err = e; renderBanner(); }
    }
    renderBanner();
    await initAlerts();
    renderBadge();
    route();
    registerSW();

    setInterval(() => { if (!document.hidden) refreshState(); }, 10000);
    setInterval(() => { if (!document.hidden) pollAlerts(); }, 5000);
    setInterval(() => {
      const n = $('#scan-age');
      if (n && S.state) n.innerHTML = scanText();
      const stale = S.state && scanAge() > 240;
      const live = $('.pill-live'), stp = $('.pill-stale');
      if (S.state && ((stale && live) || (!stale && stp))) renderStatus();
    }, 1000);
  }

  K.refreshState = refreshState;
  K.pollAlerts = pollAlerts;
  K.views = K.views || {};
  document.addEventListener('DOMContentLoaded', boot);
})();
