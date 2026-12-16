/* Kool Money ATM - overlay views: Alerts, Symbols, Log, Settings, Signal detail. */
(function () {
  'use strict';
  const K = window.KMA;
  const { $, $$, esc, ic, fmtPrice } = K;
  const S = K.S;
  const st = K.settings;
  K.views = K.views || {};

  /* ---------- shared helpers ---------- */
  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
    return new Promise((resolve, reject) => {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.cssText = 'position:fixed;top:0;left:0;opacity:0';
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand('copy') ? resolve() : reject(new Error('copy failed')); } catch (e) { reject(e); } finally { ta.remove(); }
    });
  }

  const modeChip = (m) => { const x = K.MODES[m]; return x ? `<span class="mchip" style="--mc:${x.color}"><i></i>${x.label}</span>` : ''; };
  const dirPill = (d) => `<span class="dir ${d === 'BUY' ? 'buy' : 'sell'}">${K.ic(d === 'BUY' ? 'up' : 'down')}${d}</span>`;
  const rClass = (v) => (v > 0 ? 'pos' : v < 0 ? 'neg' : '');

  /* ======================================================================
     ALERTS
     ====================================================================== */
  let unreadAtOpen = 0;
  function alertsRender() {
    const host = $('#alerts-body');
    const list = S.alerts;
    let html = '';
    if (!st.notify) {
      html += `<div class="note-card">${ic('bell')}<div><b>Get pinged in the background</b><p>Turn on notifications in <button class="linkbtn" data-open="settings">Settings</button> to hear about super trades even with the app closed.</p></div></div>`;
    }
    if (!list.length) {
      html += `<div class="empty"><div class="empty-art">${ic('bell')}</div><h3>No alerts yet</h3><p>New ideas, super trades and target hits land here. Leave the app open and they pop up on screen too.</p></div>`;
    } else {
      html += '<ul class="alist">' + list.map((a, i) => {
        const meta = K.ALERT_META[a.type] || K.ALERT_META.new;
        return `<li><button class="aitem ${meta.cls} ${i < unreadAtOpen ? 'unread' : ''}" data-alert="${a.id}">
          <span class="a-ic">${ic(meta.icon)}</span>
          <span class="a-tx"><b>${esc(a.title)}</b><span>${esc(a.body || '')}</span></span>
          <span class="a-time">${K.ago(a.ts)}</span></button></li>`;
      }).join('') + '</ul>';
    }
    host.innerHTML = html;
  }

  K.views.alerts = {
    render: alertsRender,
    async open() {
      unreadAtOpen = S.unread;
      alertsRender();
      try {
        const r = await K.api('alerts');
        (r.alerts || []).forEach((a) => { if (!S.seen.has(a.id)) { S.seen.add(a.id); } });
        S.alerts = r.alerts || S.alerts;
        alertsRender();
      } catch (e) { /* keep what we have */ }
      K.markAlertsRead();
    },
  };

  /* ======================================================================
     SYMBOLS
     ====================================================================== */
  let symData = null;
  let symAt = 0;
  function symbolsRender() {
    const q = ($('#sym-search').value || '').trim().toLowerCase();
    const host = $('#symbols-body');
    if (!symData) { host.innerHTML = '<div class="sk-rows">' + '<div class="sk-line w90"></div>'.repeat(8) + '</div>'; return; }
    const rows = symData.filter((s) => !q || s.symbol.toLowerCase().includes(q) || (s.name || '').toLowerCase().includes(q));
    if (!rows.length) { host.innerHTML = `<div class="empty"><div class="empty-art">${ic('search')}</div><h3>No symbols found</h3><p>Nothing matches "${esc(q)}".</p></div>`; return; }
    host.innerHTML = K.CAT_ORDER.map((c) => {
      const items = rows.filter((s) => s.category === c);
      if (!items.length) return '';
      const meta = K.CATS[c];
      return `<section class="grp sym-grp" style="--cc:${meta.color}"><h3 class="grp-h">${ic(meta.icon)}<span>${meta.label}</span><b>${items.length}</b></h3>
        <ul class="symlist">${items.map((s) => `<li><button class="symrow" data-sym="${esc(s.symbol)}">
          <span class="s-id"><b>${esc(s.symbol)}</b><span>${esc(s.name)}</span></span>
          <span class="s-px"><b>${fmtPrice(s.price, s.digits)}</b><span class="chg ${rClass(s.change_pct)}">${s.change_pct > 0 ? '&#9650;' : s.change_pct < 0 ? '&#9660;' : ''} ${K.fmtChange(s.change_pct)}</span></span>
          <span class="s-n ${s.signals ? 'has' : ''}" aria-label="${s.signals} signals">${s.signals ? ic('bolt') + s.signals : '&ndash;'}</span>
        </button></li>`).join('')}</ul></section>`;
    }).join('');
  }

  K.views.symbols = {
    async open() {
      $('#sym-search').value = '';
      symbolsRender();
      if (!symData || Date.now() - symAt > 30000) {
        try { symData = await K.api('symbols'); symAt = Date.now(); symbolsRender(); }
        catch (e) { $('#symbols-body').innerHTML = `<div class="empty"><div class="empty-art">${ic('warn')}</div><h3>Couldn't load symbols</h3><p>The server did not answer. Try again in a moment.</p></div>`; }
      }
    },
  };

  /* ======================================================================
     LOG
     ====================================================================== */
  const L = { range: '7d', tab: 'all', brk: 'mode', data: null, shown: 60, loading: false };
  const RANGES = [['today', 'Today'], ['7d', '7 days'], ['30d', '30 days'], ['all', 'All time']];

  function statTile(label, val, sub, cls) {
    return `<div class="stat ${cls || ''}"><span class="s-l">${label}</span><b>${val}</b><span class="s-s">${sub || ''}</span></div>`;
  }

  function breakdownTable(map, kind) {
    const keys = Object.keys(map || {});
    if (!keys.length) return '<p class="muted pad">No data in this range.</p>';
    const rows = keys.map((k) => Object.assign({ k }, map[k])).sort((a, b) => (b.total_r || 0) - (a.total_r || 0));
    const maxR = Math.max(1, ...rows.map((r) => Math.abs(r.total_r || 0)));
    return `<table class="btable"><thead><tr><th>${kind}</th><th>Closed</th><th>Win rate</th><th>Total R</th></tr></thead><tbody>` + rows.map((r) => {
      let label = esc(r.k);
      let color = 'var(--ac1)';
      if (kind === 'Mode' && K.MODES[r.k]) { label = K.MODES[r.k].label; color = K.MODES[r.k].color; }
      else if (kind === 'Category' && K.CATS[r.k]) { label = K.CATS[r.k].label; color = K.CATS[r.k].color; }
      else if (kind === 'Strategy') label = esc(r.k.replace(/_/g, ' '));
      const w = Math.round((r.win_rate || 0) * 100);
      const tr = r.total_r || 0;
      return `<tr><td><span class="bname" style="--bc:${color}"><i></i>${label}</span></td><td class="num">${r.closed}</td>
        <td><span class="mbar"><i style="width:${w}%;background:${w >= 50 ? 'var(--buy)' : 'var(--sell)'}"></i></span><span class="mb-v">${w}%</span></td>
        <td><span class="dbar"><i class="${tr >= 0 ? 'pos' : 'neg'}" style="width:${(Math.abs(tr) / maxR) * 50}%"></i></span><span class="mb-v ${rClass(tr)}">${K.fmtR(tr, 1)}</span></td></tr>`;
    }).join('') + '</tbody></table>';
  }

  function logRowHTML(r) {
    const closed = r.status === 'closed' || r.outcome;
    const o = r.outcome ? K.OUTCOME[r.outcome] : null;
    const val = closed ? r.closed_r : r.pnl_r;
    const when = closed ? r.closed_at : r.created_at;
    return `<li><button class="lrow ${o ? o.cls : 'open'}" data-log-open="${esc(r.id)}">
      <span class="l-bar"></span>
      <span class="l-main"><b>${esc(r.symbol)}</b>${dirPill(r.direction)}${modeChip(r.mode)}${K.gradeBadge(r.grade)}</span>
      <span class="l-sub">${esc(r.strategy_label || r.strategy || '')} &middot; ${K.fmtDateTime(when)}</span>
      <span class="l-end">${o ? `<span class="ochip ${o.cls}">${o.label}</span>` : K.statusChip(r)}<b class="${rClass(val)}">${val != null ? K.fmtR(val, 1) : ''}</b></span>
    </button></li>`;
  }

  function bySymbolHTML(rows) {
    const map = {};
    rows.forEach((r) => {
      const m = map[r.symbol] || (map[r.symbol] = { symbol: r.symbol, category: r.category, n: 0, closed: 0, w: 0, l: 0, r: 0 });
      m.n++;
      if (r.outcome || r.status === 'closed') {
        m.closed++;
        m.r += r.closed_r || 0;
        if ((r.closed_r || 0) > 0.05) m.w++; else if ((r.closed_r || 0) < -0.05) m.l++;
      }
    });
    const arr = Object.values(map).sort((a, b) => b.r - a.r);
    const maxR = Math.max(1, ...arr.map((m) => Math.abs(m.r)));
    return '<ul class="lrows">' + arr.map((m) => {
      const c = K.CATS[m.category] || { color: '#888' };
      return `<li><button class="lrow sym" data-sym="${esc(m.symbol)}" style="--cc:${c.color}"><span class="l-bar"></span>
        <span class="l-main"><b>${esc(m.symbol)}</b><span class="muted">${m.n} signal${m.n > 1 ? 's' : ''} &middot; ${m.w}W ${m.l}L</span></span>
        <span class="l-end"><span class="dbar wide"><i class="${m.r >= 0 ? 'pos' : 'neg'}" style="width:${(Math.abs(m.r) / maxR) * 50}%"></i></span><b class="${rClass(m.r)}">${K.fmtR(m.r, 1)}</b></span></button></li>`;
    }).join('') + '</ul>';
  }

  function logRender() {
    const host = $('#log-body');
    const d = L.data;
    let html = `<div class="chips-row" role="group" aria-label="Date range">${RANGES.map(([k, lbl]) => `<button class="rchip2 ${L.range === k ? 'on' : ''}" data-range="${k}" aria-pressed="${L.range === k}">${lbl}</button>`).join('')}</div>
      <div class="log-actions"><button class="btn ghost" data-action="csv">${ic('download')}Download CSV</button></div>`;
    if (!d) {
      html += '<div class="stats">' + '<div class="stat sk"></div>'.repeat(6) + '</div><div class="sk-bar tall"></div>';
      host.innerHTML = html;
      return;
    }
    const s = d.stats || {};
    const empty = !s.closed;
    html += `<div class="stats">
      ${statTile('Closed', s.closed != null ? s.closed : '-', `${s.active || 0} active now`)}
      ${statTile('Win rate', empty ? '-' : K.fmtPct(s.win_rate), `${s.wins || 0}W &middot; ${s.losses || 0}L &middot; ${s.breakeven || 0}BE`, !empty && s.win_rate >= 0.5 ? 'good' : !empty ? 'bad' : '')}
      ${statTile('Expectancy', empty ? '-' : K.fmtR(s.expectancy_r), 'per trade', rClass(s.expectancy_r) === 'pos' ? 'good' : rClass(s.expectancy_r) === 'neg' ? 'bad' : '')}
      ${statTile('Profit factor', empty ? '-' : (s.profit_factor != null ? Number(s.profit_factor).toFixed(2) : '-'), empty ? 'wins / losses' : `avg win ${s.avg_win_r != null ? K.fmtR(s.avg_win_r, 1) : '-'}`, s.profit_factor >= 1 ? 'good' : empty ? '' : 'bad')}
      ${statTile('Total R', empty ? '-' : K.fmtR(s.total_r, 1), 'sum of results', rClass(s.total_r) === 'pos' ? 'good' : rClass(s.total_r) === 'neg' ? 'bad' : '')}
      ${statTile('Max drawdown', empty ? '-' : K.fmtR(s.max_dd_r, 1), 'worst dip', empty ? '' : 'bad')}
    </div>`;
    if (empty) {
      html += `<div class="empty log-empty"><div class="empty-art">${ic('log')}</div><h3>The journal is empty</h3><p>No closed signals yet - the journal fills as signals resolve.</p></div>`;
    } else {
      html += `<section class="panel"><h3 class="panel-h">Equity curve <span class="muted">cumulative R</span></h3><div class="eq-wrap"><canvas id="eq-canvas" aria-label="Equity curve in R" role="img"></canvas></div></section>`;
      const tabs = [['mode', 'Mode'], ['category', 'Category'], ['strategy', 'Strategy']];
      const map = L.brk === 'mode' ? d.by_mode : L.brk === 'category' ? d.by_category : d.by_strategy;
      html += `<section class="panel"><h3 class="panel-h">Breakdown</h3>
        <div class="seg" role="tablist">${tabs.map(([k, lbl]) => `<button role="tab" aria-selected="${L.brk === k}" class="${L.brk === k ? 'on' : ''}" data-brk="${k}">${lbl}</button>`).join('')}</div>
        <div class="tbl-wrap">${breakdownTable(map, tabs.find((t) => t[0] === L.brk)[1])}</div></section>`;
    }
    const rows = d.rows || [];
    html += `<section class="panel"><h3 class="panel-h">Signals <span class="muted">${rows.length}</span></h3>
      <div class="seg" role="tablist"><button role="tab" aria-selected="${L.tab === 'all'}" class="${L.tab === 'all' ? 'on' : ''}" data-ltab="all">All signals</button>
      <button role="tab" aria-selected="${L.tab === 'sym'}" class="${L.tab === 'sym' ? 'on' : ''}" data-ltab="sym">By symbol</button></div>`;
    if (!rows.length) html += '<p class="muted pad">Nothing to list in this range yet.</p>';
    else if (L.tab === 'sym') html += bySymbolHTML(rows);
    else {
      html += '<ul class="lrows">' + rows.slice(0, L.shown).map(logRowHTML).join('') + '</ul>';
      if (rows.length > L.shown) html += `<button class="btn ghost wide" data-action="log-more">Show more (${rows.length - L.shown})</button>`;
    }
    html += '</section>';
    host.innerHTML = html;
    const cv = $('#eq-canvas');
    if (cv) requestAnimationFrame(() => K.drawEquity(cv, d.equity));
  }

  async function logLoad() {
    L.data = null;
    L.shown = 60;
    logRender();
    try {
      L.data = await K.api('log?range=' + L.range);
      logRender();
    } catch (e) {
      $('#log-body').insertAdjacentHTML('beforeend', `<div class="empty"><div class="empty-art">${ic('warn')}</div><h3>Couldn't load the log</h3><p>The server did not answer.</p><button class="btn" data-action="log-retry">Try again</button></div>`);
    }
  }

  async function downloadCsv() {
    const name = `kool-money-atm-${L.range}.csv`;
    if (S.mocked) {
      const blob = new Blob([K.mock.csv(L.range)], { type: 'text/csv' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob); a.download = name; document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 2000);
      return;
    }
    const a = document.createElement('a');
    a.href = 'api/log.csv?range=' + L.range; a.download = name; document.body.appendChild(a); a.click(); a.remove();
  }

  K.views.log = { open() { logLoad(); }, render: logRender };

  /* ======================================================================
     SETTINGS
     ====================================================================== */
  const ACCENTS = [['ocean', 'Ocean', '#38bdf8', '#6366f1'], ['neon', 'Neon', '#a3e635', '#22d3ee'], ['sunset', 'Sunset', '#fb7185', '#f59e0b'], ['violet', 'Violet', '#c084fc', '#ec4899'], ['mint', 'Mint', '#34d399', '#06b6d4']];
  let health = null;

  function swRow(id, label, hint, on) {
    return `<label class="srow"><span class="s-tx"><b>${label}</b>${hint ? `<span>${hint}</span>` : ''}</span>
      <input type="checkbox" role="switch" class="sw" id="${id}" ${on ? 'checked' : ''}><span class="sw-ui" aria-hidden="true"></span></label>`;
  }

  function riskNote() {
    const amount = (st.balance * st.riskPct) / 100;
    const over = st.riskPct > 2;
    return `<p class="risk-note ${over ? 'bad' : ''}" id="risk-note">${over
      ? `${ic('warn')}<span><b>Over 2% per trade is how accounts get blown up.</b> At ${st.riskPct}% you risk ${K.fmtMoney(amount)} on every idea.</span>`
      : `<span>You risk about <b>${K.fmtMoney(amount)}</b> per trade (${st.riskPct}% of ${K.fmtMoney(st.balance, 0)}).</span>`}</p>`;
  }

  function settingsRender() {
    const notifSupported = 'Notification' in window;
    const denied = notifSupported && Notification.permission === 'denied';
    $('#settings-body').innerHTML = `
      <section class="panel">
        <h3 class="panel-h">Account &amp; risk</h3>
        <div class="field"><label for="set-balance">Account balance</label>
          <div class="input-wrap"><span class="pre">$</span><input id="set-balance" type="number" inputmode="decimal" min="0" step="100" value="${st.balance}"></div></div>
        <div class="field"><label for="set-risk">Risk per trade</label>
          <div class="input-wrap"><input id="set-risk" type="number" inputmode="decimal" min="0.1" max="100" step="0.1" value="${st.riskPct}"><span class="post">%</span></div>
          <div class="presets" role="group" aria-label="Risk presets">${[0.5, 1, 1.5, 2].map((p) => `<button class="preset ${st.riskPct === p ? 'on' : ''}" data-risk="${p}">${p}%</button>`).join('')}</div></div>
        ${riskNote()}
      </section>
      <section class="panel">
        <h3 class="panel-h">Alerts</h3>
        ${swRow('set-notify', 'Browser notifications', notifSupported ? (denied ? 'Blocked in your browser settings' : 'Super trades &amp; new ideas while the app is in the background') : 'Not supported on this browser', st.notify && !denied)}
        ${swRow('set-sound', 'Sound', 'A short beep when an alert arrives', st.sound)}
        ${swRow('set-vibrate', 'Vibration', 'Buzz on super trades (phones that support it)', st.vibrate)}
        <div class="btn-row"><button class="btn ghost" data-action="test-alert">${ic('bell')}Send test alert</button></div>
      </section>
      <section class="panel">
        <h3 class="panel-h">What to show</h3>
        <div class="field"><label>Minimum grade to show</label>
          <div class="seg" role="radiogroup" aria-label="Minimum grade">${K.GRADES.map((g) => `<button role="radio" aria-checked="${st.minGrade === g}" class="${st.minGrade === g ? 'on' : ''}" data-grade="${g}">${g}</button>`).join('')}</div></div>
        ${swRow('set-hide', 'Hide setups', 'Only show NOW and ACTIVE ideas', st.hideSetups)}
      </section>
      <section class="panel">
        <h3 class="panel-h">Theme accent</h3>
        <div class="swatches" role="radiogroup" aria-label="Theme accent">${ACCENTS.map(([k, n, c1, c2]) => `<button class="swatch ${st.accent === k ? 'on' : ''}" role="radio" aria-checked="${st.accent === k}" aria-label="${n}" data-accent="${k}" style="--c1:${c1};--c2:${c2}"><i></i><span>${n}</span></button>`).join('')}</div>
      </section>
      <section class="panel disclaimer">
        <h3 class="panel-h">${ic('info')} Read this once</h3>
        <p><b>Signals are ideas, not financial advice.</b> No system wins every trade - losing streaks are normal. Risk small, use the stop, and never trade money you cannot afford to lose.</p>
      </section>
      <section class="panel about">
        <h3 class="panel-h">About</h3>
        <p class="muted">Kool Money ATM ${health ? 'server v' + esc(health.version) + ' &middot; up ' + Math.round(health.uptime / 60) + ' min &middot; source ' + esc(health.data_source) + (health.demo ? ' (demo)' : '') : ''}${S.mocked ? ' &middot; <b>mock data</b>' : ''}</p>
        <div class="btn-row">
          ${S.mocked ? '<a class="btn ghost" href="./">Leave mock mode</a>' : '<a class="btn ghost" href="?mock=1">Try mock data</a>'}
          <button class="btn ghost danger" data-action="reset-settings">Reset settings</button>
        </div>
      </section>`;
  }

  function onSettingsInput(e) {
    const t = e.target;
    if (t.id === 'set-balance') {
      const v = parseFloat(t.value);
      if (v >= 0) { st.balance = v; K.saveSettings(); $('#risk-note').outerHTML = riskNote(); K.refreshHome(); }
    } else if (t.id === 'set-risk') {
      const v = parseFloat(t.value);
      if (v > 0 && v <= 100) { st.riskPct = v; K.saveSettings(); $('#risk-note').outerHTML = riskNote(); $$('.preset').forEach((b) => b.classList.toggle('on', parseFloat(b.dataset.risk) === v)); K.refreshHome(); }
    }
  }

  async function onSettingsChange(e) {
    const t = e.target;
    if (t.id === 'set-notify') {
      if (t.checked) {
        if (!('Notification' in window)) { t.checked = false; K.toast({ title: 'Notifications are not supported here', icon: 'warn', cls: 'loss' }); return; }
        let perm = Notification.permission;
        if (perm === 'default') { try { perm = await Notification.requestPermission(); } catch (er) { perm = 'denied'; } }
        if (perm !== 'granted') { t.checked = false; st.notify = false; K.saveSettings(); K.toast({ title: 'Notifications blocked', body: 'Allow them in your browser settings to turn this on.', icon: 'warn', cls: 'loss' }); settingsRender(); return; }
        st.notify = true;
        K.toast({ title: 'Notifications on', body: 'You will get alerts while the app is in the background.', icon: 'bell', cls: 'win' });
      } else st.notify = false;
    } else if (t.id === 'set-sound') { st.sound = t.checked; if (t.checked) K.beep('new'); }
    else if (t.id === 'set-vibrate') { st.vibrate = t.checked; if (t.checked && navigator.vibrate) navigator.vibrate(60); }
    else if (t.id === 'set-hide') { st.hideSetups = t.checked; }
    else return;
    K.saveSettings();
    K.refreshHome();
  }

  function onSettingsClick(e) {
    const b = e.target.closest('button');
    if (!b) return;
    if (b.dataset.risk) { st.riskPct = parseFloat(b.dataset.risk); K.saveSettings(); $('#set-risk').value = st.riskPct; $('#risk-note').outerHTML = riskNote(); $$('.preset').forEach((x) => x.classList.toggle('on', x === b)); K.refreshHome(); }
    else if (b.dataset.grade) { st.minGrade = b.dataset.grade; K.saveSettings(); $$('[data-grade]').forEach((x) => { const on = x === b; x.classList.toggle('on', on); x.setAttribute('aria-checked', on); }); K.refreshHome(); }
    else if (b.dataset.accent) { st.accent = b.dataset.accent; K.saveSettings(); K.applyAccent(); $$('.swatch').forEach((x) => { const on = x === b; x.classList.toggle('on', on); x.setAttribute('aria-checked', on); }); }
    else if (b.dataset.action === 'test-alert') {
      const a = { id: 'test-' + Date.now(), type: 'super', title: 'TEST: SUPER TRADE EURUSD SELL', body: 'This is what an alert looks like.', symbol: null, mode: null };
      K.toast({ title: a.title, body: a.body, icon: 'flame', cls: 'super', ms: 6000 });
      if (st.sound) K.beep('super');
      if (st.vibrate && navigator.vibrate) navigator.vibrate([120, 70, 120]);
      K.systemNotify(a, true);
    } else if (b.dataset.action === 'reset-settings') {
      Object.assign(st, K.defaults);
      K.saveSettings(); K.applyAccent(); settingsRender(); S.flt.aligned = false; K.refreshHome();
      K.toast({ title: 'Settings reset', icon: 'check', cls: 'win', ms: 2500 });
    }
  }

  K.views.settings = {
    async open() {
      settingsRender();
      if (!health) { try { health = await K.api('health'); settingsRender(); } catch (e) { /* ignore */ } }
    },
  };

  /* ======================================================================
     SIGNAL DETAIL
     ====================================================================== */
  const D = { symbol: null, mode: null, data: null, sig: null, chart: null, timer: null, req: 0 };
  const LAYERS = [['ema', 'EMA'], ['levels', 'Levels'], ['zones', 'Zones'], ['swings', 'Swings']];

  function detailSig() {
    const d = D.data;
    if (d && d.signal) return d.signal;
    return S.fallback[D.symbol + ':' + D.mode] || null;
  }

  function modeSwitchHTML() {
    const d = D.data;
    const have = {};
    if (d) {
      if (d.signal) have[d.signal.mode] = d.signal;
      (d.other_signals || []).forEach((s) => { have[s.mode] = s; });
    }
    return K.MODE_ORDER.map((m) => {
      const mm = K.MODES[m];
      const s = have[m];
      return `<button class="mswitch ${D.mode === m ? 'on' : ''} ${s ? 'has' : ''}" data-dmode="${m}" style="--mc:${mm.color}" aria-pressed="${D.mode === m}">
        <i></i><span>${mm.label}</span>${s ? `<em class="${s.direction === 'BUY' ? 'buy' : 'sell'}">${s.direction === 'BUY' ? '&#9650;' : '&#9660;'}</em>` : '<em class="none">&ndash;</em>'}</button>`;
    }).join('');
  }

  function heroHTML() {
    const sig = detailSig();
    const d = D.data;
    if (!sig) {
      const m = K.MODES[D.mode];
      return `<div class="d-hero nosig"><div class="d-hero-row"><div><h3>No open ${m ? m.label : ''} signal</h3>
        <p class="muted">${esc(D.symbol)} has no live idea on this timeframe right now. The chart below still shows price, levels and zones. ${d && (d.other_signals || []).length ? 'Other modes do have signals - pick one above.' : ''}</p></div></div></div>`;
    }
    const buy = sig.direction === 'BUY';
    const closed = sig.status === 'closed' || sig.outcome;
    const o = sig.outcome ? K.OUTCOME[sig.outcome] : null;
    const price = d && d.candles && d.candles.length ? d.candles[d.candles.length - 1][4] : sig.price;
    const view = Object.assign({}, sig, { price: closed ? sig.price : price });
    return `<div class="d-hero ${buy ? 'buy' : 'sell'} ${sig.super ? 'super' : ''}">
      ${sig.super ? `<div class="super-banner">${ic('flame')}<b>SUPER TRADE</b><span class="sb-agree">${sig.agree} modes agree</span><span class="dots">${(K.MODE_ORDER).map((m) => `<i class="md ${(sig.agree_modes || []).includes(m) ? 'on' : ''}" style="--mc:${K.MODES[m].color}" title="${K.MODES[m].label}"></i>`).join('')}</span></div>` : ''}
      <div class="d-hero-row">
        <div class="d-hero-l">
          <div class="c-chips">${dirPill(sig.direction)}${closed && o ? `<span class="ochip ${o.cls}">CLOSED &middot; ${o.label} ${sig.closed_r != null ? K.fmtR(sig.closed_r, 1) : ''}</span>` : K.statusChip(sig)}${K.gradeBadge(sig.grade, true)}${modeChip(sig.mode)}</div>
          <div class="d-price">${fmtPrice(view.price, sig.digits)}<small>last price</small></div>
          <p class="c-strat">${esc(sig.strategy_label || sig.strategy)}${sig.round_level && sig.round_level.tier >= 2 ? ` <span class="rl t${sig.round_level.tier}">@ ${esc(sig.round_level.label)}</span>` : ''}</p>
        </div>
        ${K.ringHTML(sig.score, sig.grade, 76)}
      </div>
      ${closed ? '' : K.ladderHTML(view)}
    </div>`;
  }

  function planHTML(sig) {
    const d = sig.digits;
    const rows = [
      ['Entry', fmtPrice(sig.entry, d), sig.status === 'setup' ? 'wait for trigger' : 'trigger fired', 'entry'],
      ['Stop', fmtPrice(sig.stop, d), `${K.fmtUnits(sig.risk_units, sig.unit)} &middot; -1R`, 'stop'],
    ];
    [1, 2, 3].forEach((n) => {
      const r = K.tpR(sig, n);
      rows.push([`TP${n}`, fmtPrice(sig['tp' + n], d), `${K.fmtUnits(sig['tp' + n + '_units'], sig.unit)} &middot; ${r != null ? '+' + r.toFixed(1) + 'R' : ''}`, 'tp']);
    });
    return `<table class="plan"><tbody>${rows.map(([a, b, c, cls]) => `<tr class="${cls}"><th scope="row">${a}</th><td class="px">${b}</td><td class="dist">${c}</td></tr>`).join('')}
      <tr class="sum"><th scope="row">Reward : risk</th><td class="px">${sig.rr != null ? Number(sig.rr).toFixed(1) : '-'}</td><td class="dist">to TP2${sig.htf_trend ? ' &middot; ' + esc(sig.htf) + ' trend ' + esc(sig.htf_trend) : ''}</td></tr></tbody></table>
      <p class="mini-stats">${sig.rsi != null ? `RSI <b>${Number(sig.rsi).toFixed(0)}</b>` : ''} ${sig.adx != null ? `&middot; ADX <b>${Number(sig.adx).toFixed(0)}</b>` : ''} ${sig.atr != null ? `&middot; ATR <b>${fmtPrice(sig.atr, sig.digits)}</b>` : ''}</p>`;
  }

  function calcHTML(sig) {
    const lot = K.calcLots(sig, st.balance, st.riskPct);
    if (!lot) return '<p class="muted pad">Position sizing is not available for this symbol.</p>';
    const over = st.riskPct > 2;
    const tps = [1, 2, 3].map((n) => { const r = K.tpR(sig, n); return r != null ? `<div><span>TP${n}</span><b class="pos">+${K.fmtMoney(lot.risk * r)}</b></div>` : ''; }).join('');
    return `<div class="calc-in">
        <label>Balance<div class="input-wrap sm"><span class="pre">$</span><input id="c-bal" type="number" inputmode="decimal" min="0" step="100" value="${st.balance}"></div></label>
        <label>Risk %<div class="input-wrap sm"><input id="c-risk" type="number" inputmode="decimal" min="0.1" max="100" step="0.1" value="${st.riskPct}"><span class="post">%</span></div></label>
      </div>
      ${over ? `<p class="risk-note bad">${ic('warn')}<span><b>Over 2% per trade is how accounts get blown up.</b></span></p>` : ''}
      <div class="calc-out">
        <div class="big"><span>Position size</span><b>${lot.lots.toFixed(lot.dec)} <small>lots</small></b></div>
        <div class="big"><span>$ at risk</span><b class="neg">${K.fmtMoney(lot.risk)}</b></div>
      </div>
      <div class="calc-tps">${tps}</div>
      ${lot.forced ? `<p class="risk-note bad">${ic('warn')}<span>Your target risk (${K.fmtMoney(lot.target)}) is below one minimum lot, so the smallest size risks ${K.fmtMoney(lot.risk)} (${lot.effPct.toFixed(1)}%).</span></p>` : `<p class="muted small">Effective risk ${lot.effPct.toFixed(2)}% of balance &middot; ${K.fmtMoney(sig.sizing.risk_per_lot_usd)} per 1.00 lot if the stop hits.</p>`}`;
  }

  function breakdownHTML(sig) {
    const b = sig.breakdown || {};
    const maxes = Object.assign({}, K.BREAKDOWN_MAX, sig.breakdown_max || {});
    return K.BREAKDOWN_ORDER.filter((k) => b[k] != null).map((k) => {
      const v = b[k];
      const w = Math.min(100, (Math.abs(v) / (maxes[k] || 20)) * 100);
      return `<div class="bd" title="${esc(K.BREAKDOWN_HINT[k] || '')}"><span class="bd-l">${k}</span>
        <span class="bd-bar"><i class="${v < 0 ? 'neg' : ''}" style="width:${w}%;--kc:${K.KIND_COLORS[k] || '#8fa0d0'}"></i></span><b>${v > 0 ? '+' : ''}${v}</b></div>`;
    }).join('');
  }

  function reasonsHTML(sig) {
    const rs = (sig.reasons || []).slice().sort((a, b) => (b.weight || 0) - (a.weight || 0));
    if (!rs.length) return '<p class="muted">No reasons listed.</p>';
    return '<ul class="reasons">' + rs.map((r) => `<li style="--kc:${K.KIND_COLORS[r.kind] || '#8fa0d0'}"><i></i><span>${esc(r.tag)}</span><em>${esc(r.kind)}</em><b>${r.weight > 0 ? '+' : ''}${r.weight}</b></li>`).join('') + '</ul>';
  }

  function readoutHTML(c) {
    const d = D.data;
    if (!c) return '';
    const dg = d.digits;
    const up = c[4] >= c[1];
    return `<span class="ro-t">${/d|w/.test(d.tf || '') ? K.fmtDate(c[0]) : K.fmtDateTime(c[0])}</span>
      <span>O <b>${fmtPrice(c[1], dg)}</b></span><span>H <b>${fmtPrice(c[2], dg)}</b></span><span>L <b>${fmtPrice(c[3], dg)}</b></span>
      <span>C <b class="${up ? 'pos' : 'neg'}">${fmtPrice(c[4], dg)}</b></span>${c[5] ? `<span>V <b>${Math.round(c[5]).toLocaleString('en-US')}</b></span>` : ''}`;
  }

  function detailSkeleton() {
    $('#detail-body').innerHTML = `<div class="d-skel"><div class="sk-bar tall"></div><div class="sk-bar chart"></div><div class="sk-line w90"></div><div class="sk-line w60"></div></div>`;
  }

  function detailError(msg) {
    $('#detail-body').innerHTML = `<div class="empty"><div class="empty-art">${ic('warn')}</div><h3>Couldn't load ${esc(D.symbol)}</h3><p>${esc(msg)}</p><button class="btn" data-action="detail-retry">Try again</button></div>`;
  }

  function detailRender() {
    const d = D.data;
    const sig = detailSig();
    D.sig = sig;
    const cat = K.CATS[d.category || (sig && sig.category)] || null;
    $('#detail-title').textContent = d.symbol;
    const name = (sig && sig.name) || (symData && (symData.find((x) => x.symbol === d.symbol) || {}).name) || '';
    $('#detail-sub').innerHTML = `${cat ? `<span class="catdot" style="--cc:${cat.color}"></span>` : ''}${esc(name)} &middot; ${esc(d.tf)} chart`;
    $('#detail-copy-top').hidden = !sig;

    const layerBtns = LAYERS.map(([k, lbl]) => `<button class="lyr ${D.chart && !D.chart.layers[k] ? '' : 'on'}" data-layer="${k}" aria-pressed="${!D.chart || D.chart.layers[k]}">${lbl}</button>`).join('');
    let html = `<div class="d-modes" role="group" aria-label="Timeframe mode">${modeSwitchHTML()}</div>
      <div class="d-cols">
      <div class="d-col-main">
        <div id="d-hero">${heroHTML()}</div>
        <section class="chartcard">
          <div class="ch-bar">
            <div class="lyrs" role="group" aria-label="Chart layers">${layerBtns}</div>
            <div class="zoom" role="group" aria-label="Chart zoom">
              <button class="icon-btn sm" data-zoom="in" aria-label="Zoom in">${ic('plus')}</button>
              <button class="icon-btn sm" data-zoom="out" aria-label="Zoom out">${ic('minus')}</button>
              <button class="icon-btn sm" data-zoom="reset" aria-label="Reset chart view">${ic('reset')}</button>
            </div>
          </div>
          <div class="readout" id="d-readout" aria-live="off"></div>
          <div class="chart-wrap"><canvas id="d-canvas" tabindex="0" aria-label="${esc(d.symbol)} candlestick chart with levels and trade plan"></canvas></div>
          <div class="legend"><span><i style="background:#4cc9f0"></i>EMA fast</span><span><i style="background:#ffb347"></i>EMA slow</span><span><i class="gold"></i>Round no.</span><span><i class="vio"></i>Prime</span><span><i class="blu"></i>Swing / PDH-PDL</span></div>
        </section>`;
    if (sig && sig.note) html += `<section class="note-bubble">${ic('info')}<div><b>In plain English</b><p>${esc(sig.note)}</p></div></section>`;
    html += '</div>';
    if (sig) {
      html += `<div class="d-col-side">
        <section class="panel"><h3 class="panel-h">Trade plan</h3><div id="d-plan">${planHTML(sig)}</div></section>
        <section class="panel"><h3 class="panel-h">Risk calculator</h3><div id="d-calc">${calcHTML(sig)}</div></section>
        <section class="panel"><h3 class="panel-h">Score breakdown <span class="muted">${sig.score}/100</span></h3><div class="bds">${breakdownHTML(sig)}</div></section>
        <section class="panel"><h3 class="panel-h">Why this idea</h3>${reasonsHTML(sig)}</section>
      </div>`;
    }
    html += '</div>';
    if (sig) html += `<div class="d-actions"><button class="btn primary wide" data-action="copy-plan">${ic('copy')}Copy trade plan</button></div>`;
    html += '<p class="d-foot">Signals are ideas, not financial advice. No system wins every trade.</p>';
    $('#detail-body').innerHTML = html;

    const canvas = $('#d-canvas');
    const layers = D.chart ? D.chart.layers : null;
    if (D.chart) D.chart = null;
    D.chart = new K.CandleChart(canvas, { onCross: (c) => { $('#d-readout').innerHTML = readoutHTML(c || lastCandle()); } });
    if (layers) Object.assign(D.chart.layers, layers);
    D.chart.setData(d, sig);
    $('#d-readout').innerHTML = readoutHTML(lastCandle());
  }

  function lastCandle() { const c = D.data && D.data.candles; return c && c.length ? c[c.length - 1] : null; }

  async function detailLoad(quiet) {
    const my = ++D.req;
    if (!quiet) detailSkeleton();
    try {
      const data = await K.api(`chart/${encodeURIComponent(D.symbol)}?mode=${encodeURIComponent(D.mode)}`);
      if (my !== D.req) return;
      D.data = data;
      if (quiet && D.chart) {
        D.sig = detailSig();
        D.chart.setData(data, D.sig, true);
        $('#d-hero').innerHTML = heroHTML();
        $('#d-readout').innerHTML = readoutHTML(lastCandle());
      } else detailRender();
    } catch (e) {
      if (my !== D.req) return;
      if (!quiet) detailError(e.message === 'HTTP 404' ? 'This symbol is not in the scanner universe.' : 'The server did not answer. Check your connection and try again.');
    }
  }

  K.views.detail = {
    open(args, wasOpen) {
      const [sym, mode] = args;
      if (!sym) return;
      if (wasOpen && D.symbol === sym && D.mode === mode) return;
      D.symbol = sym;
      D.mode = K.MODES[mode] ? mode : 'day';
      D.data = null;
      $('#detail-title').textContent = sym;
      $('#detail-sub').textContent = '';
      $('#detail-body').scrollTop = 0;
      detailLoad(false);
      clearInterval(D.timer);
      D.timer = setInterval(() => { if (!document.hidden) detailLoad(true); }, 15000);
    },
    close() {
      clearInterval(D.timer);
      D.req++;
      D.chart = null;
      D.symbol = null;
    },
  };

  function recalcDetail() {
    if (!D.sig) return;
    const el = $('#d-calc');
    const active = document.activeElement;
    const id = active && active.id;
    const pos = active && active.selectionStart;
    el.innerHTML = calcHTML(D.sig);
    if (id) { const n = $('#' + id); if (n) { n.focus(); try { n.setSelectionRange(pos, pos); } catch (e) { /* number inputs */ } } }
    K.refreshHome();
  }

  /* ======================================================================
     Event wiring for views
     ====================================================================== */
  function bind() {
    $('#sym-search').addEventListener('input', symbolsRender);
    $('#settings-body').addEventListener('input', onSettingsInput);
    $('#settings-body').addEventListener('change', onSettingsChange);
    $('#settings-body').addEventListener('click', onSettingsClick);

    $('#alerts-body').addEventListener('click', (e) => {
      const b = e.target.closest('[data-alert]');
      if (!b) return;
      const a = S.alerts.find((x) => String(x.id) === b.dataset.alert);
      if (a && a.symbol) K.openDetail(a.symbol, a.mode || 'day');
    });

    $('#symbols-body').addEventListener('click', (e) => {
      const b = e.target.closest('[data-sym]');
      if (b) K.openSymbol(b.dataset.sym);
    });

    $('#log-body').addEventListener('click', (e) => {
      const t = e.target;
      const r = t.closest('[data-range]');
      if (r) { L.range = r.dataset.range; logLoad(); return; }
      const bk = t.closest('[data-brk]');
      if (bk) { L.brk = bk.dataset.brk; logRender(); return; }
      const lt = t.closest('[data-ltab]');
      if (lt) { L.tab = lt.dataset.ltab; L.shown = 60; logRender(); return; }
      const sm = t.closest('[data-sym]');
      if (sm) { K.openSymbol(sm.dataset.sym); return; }
      const lo = t.closest('[data-log-open]');
      if (lo) {
        const row = (L.data.rows || []).find((x) => String(x.id) === lo.dataset.logOpen);
        if (row) K.openDetail(row.symbol, row.mode, row.status === 'closed' || row.outcome ? row : null);
        return;
      }
      const act = t.closest('[data-action]');
      if (!act) return;
      if (act.dataset.action === 'csv') downloadCsv();
      else if (act.dataset.action === 'log-more') { L.shown += 60; logRender(); }
      else if (act.dataset.action === 'log-retry') logLoad();
    });

    $('#ov-detail').addEventListener('click', async (e) => {
      const t = e.target;
      const dm = t.closest('[data-dmode]');
      if (dm) { K.go('detail', [D.symbol, dm.dataset.dmode], { replace: true }); return; }
      const ly = t.closest('[data-layer]');
      if (ly && D.chart) {
        const k = ly.dataset.layer;
        D.chart.layers[k] = !D.chart.layers[k];
        ly.classList.toggle('on', D.chart.layers[k]);
        ly.setAttribute('aria-pressed', D.chart.layers[k]);
        D.chart.draw();
        return;
      }
      const z = t.closest('[data-zoom]');
      if (z && D.chart) {
        if (z.dataset.zoom === 'in') D.chart.zoom(0.8);
        else if (z.dataset.zoom === 'out') D.chart.zoom(1.25);
        else { D.chart.resetView(); D.chart.draw(); }
        return;
      }
      const act = t.closest('[data-action]');
      if (!act) return;
      if (act.dataset.action === 'detail-retry') detailLoad(false);
      if (act.dataset.action === 'copy-plan' && D.sig) {
        const text = K.tradePlanText(D.sig, st.balance, st.riskPct);
        try { await copyText(text); K.toast({ title: 'Trade plan copied', body: D.sig.symbol + ' ' + D.sig.direction + ' - paste it anywhere.', icon: 'copy', cls: 'win', ms: 2600 }); }
        catch (er) { K.toast({ title: 'Could not copy', body: 'Select the plan manually instead.', icon: 'warn', cls: 'loss' }); }
      }
    });

    $('#ov-detail').addEventListener('input', (e) => {
      const t = e.target;
      if (t.id === 'c-bal') { const v = parseFloat(t.value); if (v >= 0) { st.balance = v; K.saveSettings(); recalcDetail(); } }
      if (t.id === 'c-risk') { const v = parseFloat(t.value); if (v > 0 && v <= 100) { st.riskPct = v; K.saveSettings(); recalcDetail(); } }
    });
  }

  document.addEventListener('DOMContentLoaded', bind);
})();
