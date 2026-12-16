/* Kool Money ATM - hand-drawn canvas charts (no libraries). */
(function () {
  'use strict';
  const K = window.KMA;

  const UP = '#22d38a';
  const DOWN = '#ff4d6d';
  const FONT = '600 10.5px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace';
  const FONT_SM = '600 9.5px ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif';

  const ZONE_STYLE = {
    ob_bull:  { fill: 'rgba(34,211,138,.16)', line: 'rgba(34,211,138,.55)', label: 'Bull OB' },
    ob_bear:  { fill: 'rgba(255,77,109,.16)', line: 'rgba(255,77,109,.55)', label: 'Bear OB' },
    fvg_bull: { fill: 'rgba(76,201,240,.14)', line: 'rgba(76,201,240,.5)', label: 'Bull FVG' },
    fvg_bear: { fill: 'rgba(255,168,107,.15)', line: 'rgba(255,168,107,.5)', label: 'Bear FVG' },
    premium:  { fill: 'rgba(255,77,109,.06)', line: 'rgba(255,77,109,.25)', label: 'Premium' },
    discount: { fill: 'rgba(34,211,138,.06)', line: 'rgba(34,211,138,.25)', label: 'Discount' },
  };

  function niceStep(range, target) {
    const raw = range / target;
    const mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const n = raw / mag;
    return (n < 1.5 ? 1 : n < 3 ? 2 : n < 7 ? 5 : 10) * mag;
  }

  function roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  function tag(ctx, text, x, y, bg, fg, align) {
    ctx.font = FONT;
    const w = ctx.measureText(text).width + 8;
    const left = align === 'right' ? x - w : x;
    ctx.fillStyle = bg;
    roundRect(ctx, left, y - 8, w, 16, 4);
    ctx.fill();
    ctx.fillStyle = fg;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(text, left + 4, y + 0.5);
  }

  class CandleChart {
    constructor(canvas, opts) {
      this.cv = canvas;
      this.ctx = canvas.getContext('2d');
      this.opts = opts || {};
      this.layers = { ema: true, levels: true, zones: true, swings: true };
      this.data = null;
      this.signal = null;
      this.view = { n: 110, off: 0 };
      this.pad = 12;
      this.cross = null;
      this.pointers = new Map();
      this.m = { l: 6, r: 64, t: 10, b: 22 };
      this._bind();
      this._ro = new ResizeObserver(() => this.resize());
      this._ro.observe(canvas.parentElement || canvas);
      this.resize();
    }

    destroy() {
      this._ro.disconnect();
      this.cv.replaceWith(this.cv.cloneNode(false));
    }

    setData(data, signal, keepView) {
      const prevN = this.data ? this.data.candles.length : 0;
      this.data = data;
      this.signal = signal || null;
      this.digits = data.digits != null ? data.digits : 2;
      const N = (data.candles || []).length;
      if (!keepView) this.resetView();
      else if (this.view.off > 0 && N > prevN) this.view.off += N - prevN;
      this._clampView();
      this.draw();
    }

    resetView() {
      const N = this.data ? this.data.candles.length : 0;
      this.view.n = K.clamp(110, 20, Math.max(20, N));
      this.view.off = 0;
    }

    zoom(factor, anchorFrac) {
      if (!this.data) return;
      const N = this.data.candles.length;
      const f = anchorFrac == null ? 1 : anchorFrac;
      const S0 = this.view.n + this.pad;
      const first = N - this.view.n - this.view.off;
      const anchorIdx = first + f * S0;
      const n = K.clamp(Math.round(this.view.n * factor), 20, Math.min(320, Math.max(20, N)));
      const S1 = n + this.pad;
      const first1 = anchorIdx - f * S1;
      this.view.n = n;
      this.view.off = Math.round(N - n - first1);
      this._clampView();
      this.draw();
    }

    _clampView() {
      const N = this.data ? this.data.candles.length : 0;
      this.view.n = K.clamp(this.view.n, 20, Math.min(320, Math.max(20, N)));
      this.view.off = K.clamp(this.view.off, -4, Math.max(0, N - 25));
    }

    resize() {
      const parent = this.cv.parentElement;
      const w = Math.max(200, parent.clientWidth);
      const h = parent.clientHeight || 340;
      const dpr = Math.min(window.devicePixelRatio || 1, 3);
      this.W = w; this.H = h; this.dpr = dpr;
      this.cv.width = Math.round(w * dpr);
      this.cv.height = Math.round(h * dpr);
      this.cv.style.width = w + 'px';
      this.cv.style.height = h + 'px';
      this.m.r = w < 420 ? 58 : 66;
      this.draw();
    }

    /* ---------- interaction ---------- */
    _bind() {
      const cv = this.cv;
      let drag = null;
      let pinch = null;
      const pos = (e) => { const r = cv.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };

      cv.addEventListener('pointerdown', (e) => {
        cv.setPointerCapture(e.pointerId);
        this.pointers.set(e.pointerId, pos(e));
        if (this.pointers.size === 1) drag = { x0: pos(e).x, off0: this.view.off, moved: false, sw: this._sw() };
        if (this.pointers.size === 2) {
          const [a, b] = [...this.pointers.values()];
          pinch = { d0: Math.hypot(a.x - b.x, a.y - b.y), n0: this.view.n };
          drag = null;
        }
      });
      cv.addEventListener('pointermove', (e) => {
        if (!this.data) return;
        const p = pos(e);
        if (this.pointers.has(e.pointerId)) this.pointers.set(e.pointerId, p);
        if (pinch && this.pointers.size === 2) {
          const [a, b] = [...this.pointers.values()];
          const d = Math.hypot(a.x - b.x, a.y - b.y);
          if (pinch.d0 > 10) {
            const mid = ((a.x + b.x) / 2 - this.m.l) / (this.W - this.m.l - this.m.r);
            const target = pinch.n0 * (pinch.d0 / d);
            this.zoom(target / this.view.n, K.clamp(mid, 0, 1));
          }
          return;
        }
        if (drag && this.pointers.has(e.pointerId)) {
          const dx = p.x - drag.x0;
          if (Math.abs(dx) > 5) drag.moved = true;
          if (drag.moved) {
            this.view.off = drag.off0 + Math.round(dx / drag.sw);
            this._clampView();
            this.cross = null;
            this.draw();
          }
        } else if (e.pointerType === 'mouse') {
          this._setCross(p);
        }
      });
      const end = (e) => {
        const wasTap = drag && !drag.moved && this.pointers.size === 1;
        const p = pos(e);
        this.pointers.delete(e.pointerId);
        if (this.pointers.size < 2) pinch = null;
        if (wasTap && e.pointerType !== 'mouse') {
          if (this.cross && Math.abs(this.cross.x - p.x) < 14) this._setCross(null);
          else this._setCross(p);
        }
        if (this.pointers.size === 0) drag = null;
      };
      cv.addEventListener('pointerup', end);
      cv.addEventListener('pointercancel', end);
      cv.addEventListener('pointerleave', (e) => { if (e.pointerType === 'mouse') this._setCross(null); });
      cv.addEventListener('wheel', (e) => {
        if (!this.data) return;
        e.preventDefault();
        if (Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
          this.view.off += Math.round(e.deltaX / this._sw());
          this._clampView();
          this.draw();
          return;
        }
        const p = pos(e);
        const f = K.clamp((p.x - this.m.l) / (this.W - this.m.l - this.m.r), 0, 1);
        this.zoom(e.deltaY > 0 ? 1.12 : 0.89, f);
      }, { passive: false });
      cv.addEventListener('keydown', (e) => {
        if (e.key === 'ArrowLeft') { this.view.off += 8; this._clampView(); this.draw(); e.preventDefault(); }
        if (e.key === 'ArrowRight') { this.view.off -= 8; this._clampView(); this.draw(); e.preventDefault(); }
        if (e.key === '+' || e.key === '=') this.zoom(0.85);
        if (e.key === '-') this.zoom(1.18);
      });
    }

    _sw() { return (this.W - this.m.l - this.m.r) / (this.view.n + this.pad); }

    _setCross(p) {
      if (!p || !this.data) {
        this.cross = null;
      } else {
        const i = this._idxAt(p.x);
        const N = this.data.candles.length;
        this.cross = i >= 0 && i < N && p.x < this.W - this.m.r ? { x: p.x, y: p.y, i } : null;
      }
      this.draw();
      if (this.opts.onCross) this.opts.onCross(this.cross ? this.data.candles[this.cross.i] : null, this.cross ? this.cross.i : -1);
    }

    _idxAt(x) {
      const N = this.data.candles.length;
      const first = N - this.view.n - this.view.off;
      return Math.floor(first + (x - this.m.l) / this._sw());
    }

    /* ---------- drawing ---------- */
    draw() {
      const ctx = this.ctx;
      if (!ctx || !this.W) return;
      ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
      ctx.clearRect(0, 0, this.W, this.H);
      const d = this.data;
      if (!d || !d.candles || !d.candles.length) {
        ctx.fillStyle = 'rgba(160,170,210,.7)';
        ctx.font = '600 13px system-ui, sans-serif';
        ctx.textAlign = 'center';
        ctx.fillText(d ? 'No candles available' : 'Loading chart...', this.W / 2, this.H / 2);
        return;
      }
      const { l, r, t, b } = this.m;
      const W = this.W, H = this.H;
      const PW = W - l - r, PH = H - t - b;
      const N = d.candles.length;
      const sw = PW / (this.view.n + this.pad);
      const first = N - this.view.n - this.view.off;
      const i0 = Math.max(0, Math.ceil(first - 0.5));
      const i1 = Math.min(N - 1, Math.floor(first + this.view.n + this.pad - 0.5));
      const xOf = (i) => l + (i - first + 0.5) * sw;
      const sig = this.signal;

      let hi = -Infinity, lo = Infinity;
      for (let i = i0; i <= i1; i++) { const c = d.candles[i]; if (c[2] > hi) hi = c[2]; if (c[3] < lo) lo = c[3]; }
      if (!isFinite(hi)) { hi = 1; lo = 0; }
      const candleRange = Math.max(hi - lo, Math.abs(hi) * 1e-6);
      if (sig) {
        const must = [sig.entry, sig.stop, sig.tp1];
        const opt = [sig.tp2, sig.tp3];
        must.forEach((v) => { if (v != null) { hi = Math.max(hi, v); lo = Math.min(lo, v); } });
        opt.forEach((v) => {
          if (v == null) return;
          const nh = Math.max(hi, v), nl = Math.min(lo, v);
          if (nh - nl <= candleRange * 1.9) { hi = nh; lo = nl; }
        });
      }
      const padY = (hi - lo) * 0.07;
      hi += padY; lo -= padY;
      const yOf = (p) => t + (1 - (p - lo) / (hi - lo)) * PH;
      const inRange = (p) => p >= lo && p <= hi;
      const dg = this.digits;

      /* grid + y axis */
      ctx.save();
      ctx.font = FONT;
      ctx.textBaseline = 'middle';
      const step = niceStep(hi - lo, 6);
      ctx.lineWidth = 1;
      for (let p = Math.ceil(lo / step) * step; p <= hi; p += step) {
        const y = Math.round(yOf(p)) + 0.5;
        ctx.strokeStyle = 'rgba(150,165,220,.08)';
        ctx.beginPath(); ctx.moveTo(l, y); ctx.lineTo(W - r, y); ctx.stroke();
        ctx.fillStyle = 'rgba(160,172,215,.75)';
        ctx.textAlign = 'left';
        ctx.fillText(K.fmtPrice(p, dg), W - r + 6, y);
      }
      /* x axis */
      const tf = d.tf || '';
      const daily = /d|w/.test(tf);
      const labels = Math.max(2, Math.floor(PW / 86));
      const stepI = Math.max(1, Math.round((i1 - i0) / labels));
      ctx.textAlign = 'center';
      ctx.textBaseline = 'alphabetic';
      ctx.fillStyle = 'rgba(160,172,215,.7)';
      let prevDay = null;
      for (let i = i0; i <= i1; i += stepI) {
        const ts = d.candles[i][0];
        const dt = new Date(ts * 1000);
        const day = dt.getDate();
        const txt = daily ? K.fmtDate(ts) : (prevDay !== null && prevDay !== day ? K.fmtDate(ts) : K.fmtClock(ts));
        prevDay = day;
        const x = xOf(i);
        ctx.strokeStyle = 'rgba(150,165,220,.06)';
        ctx.beginPath(); ctx.moveTo(Math.round(x) + 0.5, t); ctx.lineTo(Math.round(x) + 0.5, t + PH); ctx.stroke();
        ctx.fillText(txt, x, H - 7);
      }
      ctx.restore();

      /* clip plot */
      ctx.save();
      ctx.beginPath();
      ctx.rect(l, t, PW, PH);
      ctx.clip();

      /* zones */
      if (this.layers.zones) {
        ctx.font = FONT_SM;
        (d.zones || []).forEach((z) => {
          const st = ZONE_STYLE[z.kind] || ZONE_STYLE.premium;
          const yA = yOf(Math.max(z.from, z.to)), yB = yOf(Math.min(z.from, z.to));
          if (yB < t || yA > t + PH) return;
          let x0 = l;
          if (z.t0 != null) {
            let idx = 0;
            while (idx < N - 1 && d.candles[idx][0] < z.t0) idx++;
            x0 = Math.max(l, xOf(idx) - sw / 2);
          }
          ctx.fillStyle = st.fill;
          ctx.fillRect(x0, yA, W - r - x0, Math.max(1.5, yB - yA));
          ctx.strokeStyle = st.line;
          ctx.lineWidth = 1;
          ctx.beginPath(); ctx.moveTo(x0, yA + 0.5); ctx.lineTo(W - r, yA + 0.5); ctx.stroke();
          ctx.fillStyle = st.line;
          ctx.textAlign = 'left';
          ctx.textBaseline = 'top';
          if (x0 < W - r - 60) ctx.fillText(st.label, x0 + 4, yA + 3);
        });
      }

      /* levels */
      const lvlTags = [];
      if (this.layers.levels) {
        (d.levels || []).forEach((lv) => {
          if (!inRange(lv.price)) return;
          const y = Math.round(yOf(lv.price)) + 0.5;
          ctx.setLineDash([]);
          switch (lv.kind) {
            case 'round3': ctx.strokeStyle = 'rgba(255,207,74,.9)'; ctx.lineWidth = 2.5; ctx.setLineDash([9, 5]); break;
            case 'round2': ctx.strokeStyle = 'rgba(255,207,74,.55)'; ctx.lineWidth = 1.5; ctx.setLineDash([6, 5]); break;
            case 'round1': ctx.strokeStyle = 'rgba(255,225,150,.22)'; ctx.lineWidth = 1; break;
            case 'prime': ctx.strokeStyle = 'rgba(192,132,252,.8)'; ctx.lineWidth = 1; ctx.setLineDash([1.5, 4]); break;
            case 'eq': ctx.strokeStyle = 'rgba(180,190,220,.4)'; ctx.lineWidth = 1; ctx.setLineDash([2, 4]); break;
            default: ctx.strokeStyle = 'rgba(96,165,250,.75)'; ctx.lineWidth = 1.2; ctx.setLineDash([4, 3]);
          }
          ctx.beginPath(); ctx.moveTo(l, y); ctx.lineTo(W - r, y); ctx.stroke();
          ctx.setLineDash([]);
          if (lv.kind === 'round3') lvlTags.push({ y, text: lv.label || K.fmtPrice(lv.price, dg), kind: 'round3' });
          else if (lv.kind === 'round2' && PW > 300) lvlTags.push({ y, text: lv.label || K.fmtPrice(lv.price, dg), kind: 'round2' });
          else if (/pdh|pdl/.test(lv.kind)) lvlTags.push({ y, text: lv.kind.toUpperCase(), kind: 'pd' });
          else if (lv.kind === 'prime') lvlTags.push({ y, text: 'prime ' + (lv.label || ''), kind: 'prime' });
        });
      }

      /* risk / reward boxes */
      let sigStartX = null;
      if (sig && sig.entry != null && sig.stop != null) {
        let si = N - 1;
        if (sig.created_at) { si = 0; while (si < N - 1 && d.candles[si + 1][0] <= sig.created_at) si++; }
        sigStartX = Math.max(l, xOf(si));
        const x0 = sigStartX, x1 = W - r;
        const yE = yOf(sig.entry), yS = yOf(sig.stop);
        ctx.fillStyle = 'rgba(255,77,109,.16)';
        ctx.fillRect(x0, Math.min(yE, yS), x1 - x0, Math.abs(yS - yE));
        const far = sig.tp2 != null ? sig.tp2 : sig.tp1;
        if (far != null) {
          const yT = yOf(far);
          ctx.fillStyle = 'rgba(34,211,138,.14)';
          ctx.fillRect(x0, Math.min(yE, yT), x1 - x0, Math.abs(yT - yE));
        }
        if (sig.tp3 != null && sig.tp2 != null) {
          const y2 = yOf(sig.tp2), y3 = yOf(sig.tp3);
          ctx.fillStyle = 'rgba(34,211,138,.06)';
          ctx.fillRect(x0, Math.min(y2, y3), x1 - x0, Math.abs(y3 - y2));
        }
      }

      /* EMA */
      if (this.layers.ema && d.ema) {
        [['slow', '#ffb347'], ['fast', '#4cc9f0']].forEach(([k, col]) => {
          const arr = d.ema[k];
          if (!arr) return;
          ctx.strokeStyle = col;
          ctx.lineWidth = 1.4;
          ctx.beginPath();
          let started = false;
          for (let i = i0; i <= i1; i++) {
            const v = arr[i];
            if (v == null) { started = false; continue; }
            const x = xOf(i), y = yOf(v);
            if (!started) { ctx.moveTo(x, y); started = true; } else ctx.lineTo(x, y);
          }
          ctx.stroke();
        });
      }

      /* candles */
      const bw = Math.max(1, Math.min(sw * 0.7, 14));
      for (let i = i0; i <= i1; i++) {
        const c = d.candles[i];
        const up = c[4] >= c[1];
        const x = xOf(i);
        const col = up ? UP : DOWN;
        ctx.strokeStyle = col;
        ctx.fillStyle = col;
        ctx.lineWidth = 1;
        const xr = Math.round(x) + 0.5;
        ctx.beginPath(); ctx.moveTo(xr, yOf(c[2])); ctx.lineTo(xr, yOf(c[3])); ctx.stroke();
        const yO = yOf(c[1]), yC = yOf(c[4]);
        ctx.fillRect(Math.round(x - bw / 2), Math.min(yO, yC), Math.max(1, Math.round(bw)), Math.max(1, Math.abs(yC - yO)));
      }

      /* swings */
      if (this.layers.swings && d.swings) {
        ctx.font = FONT_SM;
        ctx.textAlign = 'center';
        const lastX = { hi: -99, lo: -99 };
        d.swings.forEach((s) => {
          let idx = -1;
          for (let i = 0; i < N; i++) { if (d.candles[i][0] >= s.t) { idx = i; break; } }
          if (idx < i0 || idx > i1) return;
          const high = s.type === 'HH' || s.type === 'LH';
          const x = xOf(idx), y = yOf(s.price) + (high ? -6 : 12);
          const slot = high ? 'hi' : 'lo';
          if (x - lastX[slot] < 22) return;
          lastX[slot] = x;
          ctx.fillStyle = high ? (s.type === 'HH' ? '#7dffc0' : '#ff9ab0') : (s.type === 'HL' ? '#7dffc0' : '#ff9ab0');
          ctx.textBaseline = 'middle';
          ctx.fillText(s.type, x, y);
        });
      }

      /* signal lines */
      const sigTags = [];
      if (sig) {
        const defs = [
          ['entry', 'ENTRY', '#e8edff', 1.6, []],
          ['stop', 'SL', '#ff4d6d', 1.8, []],
          ['tp1', 'TP1', '#5df2b0', 1.4, [6, 4]],
          ['tp2', 'TP2', '#22d38a', 1.4, [6, 4]],
          ['tp3', 'TP3', '#12b57a', 1.4, [6, 4]],
        ];
        defs.forEach(([k, label, col, lw, dash]) => {
          const v = sig[k];
          if (v == null) return;
          const inr = inRange(v);
          const y = inr ? yOf(v) : (v > hi ? t + 8 : t + PH - 8);
          if (inr) {
            ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.setLineDash(dash);
            ctx.beginPath(); ctx.moveTo(sigStartX != null ? Math.max(l, sigStartX - 4) : l, Math.round(y) + 0.5); ctx.lineTo(W - r, Math.round(y) + 0.5); ctx.stroke();
            ctx.setLineDash([]);
          }
          sigTags.push({ y, label, col, v, off: !inr, up: v > hi });
        });
        if (sigStartX != null) {
          const yE = yOf(sig.entry);
          if (inRange(sig.entry)) {
            ctx.fillStyle = sig.direction === 'BUY' ? UP : DOWN;
            ctx.beginPath();
            const dirUp = sig.direction === 'BUY';
            const bx = sigStartX, by = yE + (dirUp ? 13 : -13);
            ctx.moveTo(bx, by + (dirUp ? -8 : 8));
            ctx.lineTo(bx - 6, by + (dirUp ? 4 : -4));
            ctx.lineTo(bx + 6, by + (dirUp ? 4 : -4));
            ctx.closePath(); ctx.fill();
          }
        }
      }
      ctx.restore();

      /* level tags (left, inside the plot) */
      lvlTags.forEach((tg) => {
        if (tg.kind === 'round3') tag(ctx, tg.text, l + 3, tg.y, 'rgba(255,207,74,.95)', '#2a1d00');
        else if (tg.kind === 'round2') tag(ctx, tg.text, l + 3, tg.y, 'rgba(255,207,74,.22)', '#ffe29a');
        else if (tg.kind === 'pd') tag(ctx, tg.text, W - r - 3, tg.y, 'rgba(96,165,250,.25)', '#a9ceff', 'right');
        else if (tg.kind === 'prime') tag(ctx, tg.text, W - r - 3, tg.y, 'rgba(192,132,252,.22)', '#dcbcff', 'right');
      });

      /* signal price tags on axis, de-overlapped */
      sigTags.sort((a, b) => a.y - b.y);
      for (let k = 1; k < sigTags.length; k++) {
        if (sigTags[k].y - sigTags[k - 1].y < 15) sigTags[k].y = sigTags[k - 1].y + 15;
      }
      sigTags.forEach((tg) => {
        const txt = (tg.off ? (tg.up ? '\u2191 ' : '\u2193 ') : '') + tg.label + ' ' + K.fmtPrice(tg.v, dg);
        ctx.font = FONT;
        const w = ctx.measureText(txt).width + 8;
        const x = Math.min(W - w - 1, W - r + 1);
        ctx.fillStyle = tg.col;
        roundRect(ctx, x, tg.y - 8, w, 16, 4);
        ctx.fill();
        ctx.fillStyle = tg.label === 'ENTRY' ? '#10183a' : '#06140d';
        if (tg.label === 'SL') ctx.fillStyle = '#fff';
        ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
        ctx.fillText(txt, x + 4, tg.y + 0.5);
      });

      /* last price tag */
      const last = d.candles[N - 1];
      if (last && N - 1 <= i1 && inRange(last[4]) && !sigTags.some((tg) => Math.abs(tg.y - yOf(last[4])) < 15)) {
        tag(ctx, K.fmtPrice(last[4], dg), W - r + 1, yOf(last[4]), last[4] >= last[1] ? UP : DOWN, '#06140d');
      }

      /* crosshair */
      if (this.cross) {
        const c = d.candles[this.cross.i];
        const x = xOf(this.cross.i);
        ctx.save();
        ctx.strokeStyle = 'rgba(220,230,255,.45)';
        ctx.setLineDash([3, 3]);
        ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(Math.round(x) + 0.5, t); ctx.lineTo(Math.round(x) + 0.5, t + PH); ctx.stroke();
        const cy = K.clamp(this.cross.y, t, t + PH);
        ctx.beginPath(); ctx.moveTo(l, cy); ctx.lineTo(W - r, cy); ctx.stroke();
        ctx.restore();
        const price = lo + (1 - (cy - t) / PH) * (hi - lo);
        tag(ctx, K.fmtPrice(price, dg), W - r + 1, cy, '#dfe6ff', '#10183a');
        tag(ctx, daily ? K.fmtDate(c[0]) : K.fmtClock(c[0]), K.clamp(x - 18, l, W - r - 40), H - 9, '#dfe6ff', '#10183a');
      }
    }
  }

  /* ---------- equity curve (in R) ---------- */
  function drawEquity(canvas, points) {
    const parent = canvas.parentElement;
    const w = Math.max(200, parent.clientWidth);
    const h = parent.clientHeight || 160;
    const dpr = Math.min(window.devicePixelRatio || 1, 3);
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    canvas.style.width = w + 'px';
    canvas.style.height = h + 'px';
    const ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    if (!points || points.length < 2) {
      ctx.fillStyle = 'rgba(160,170,210,.7)';
      ctx.font = '600 12px system-ui, sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText('Not enough closed signals for a curve yet', w / 2, h / 2);
      return;
    }
    const m = { l: 38, r: 12, t: 14, b: 20 };
    const xs = points.map((p) => p[0]);
    const ys = points.map((p) => p[1]);
    const x0 = Math.min(...xs), x1 = Math.max(...xs);
    let y0 = Math.min(0, ...ys), y1 = Math.max(0, ...ys);
    if (y1 - y0 < 1) { y1 += 0.5; y0 -= 0.5; }
    const pad = (y1 - y0) * 0.1;
    y0 -= pad; y1 += pad;
    const X = (v) => m.l + ((v - x0) / Math.max(1, x1 - x0)) * (w - m.l - m.r);
    const Y = (v) => m.t + (1 - (v - y0) / (y1 - y0)) * (h - m.t - m.b);
    const lastV = ys[ys.length - 1];
    const col = lastV >= 0 ? '#22d38a' : '#ff4d6d';

    ctx.font = FONT;
    ctx.textBaseline = 'middle';
    const step = niceStep(y1 - y0, 4);
    for (let v = Math.ceil(y0 / step) * step; v <= y1; v += step) {
      const y = Math.round(Y(v)) + 0.5;
      ctx.strokeStyle = Math.abs(v) < 1e-9 ? 'rgba(220,230,255,.35)' : 'rgba(150,165,220,.1)';
      ctx.setLineDash(Math.abs(v) < 1e-9 ? [4, 4] : []);
      ctx.beginPath(); ctx.moveTo(m.l, y); ctx.lineTo(w - m.r, y); ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = 'rgba(160,172,215,.8)';
      ctx.textAlign = 'right';
      ctx.fillText(v.toFixed(step < 1 ? 1 : 0) + 'R', m.l - 5, y);
    }
    ctx.textAlign = 'center';
    ctx.textBaseline = 'alphabetic';
    ctx.fillStyle = 'rgba(160,172,215,.7)';
    [0, 0.5, 1].forEach((f, k) => {
      ctx.textAlign = k === 0 ? 'left' : k === 2 ? 'right' : 'center';
      ctx.fillText(K.fmtDate(x0 + (x1 - x0) * f), m.l + f * (w - m.l - m.r), h - 5);
    });

    const grad = ctx.createLinearGradient(0, m.t, 0, h - m.b);
    grad.addColorStop(0, lastV >= 0 ? 'rgba(34,211,138,.38)' : 'rgba(255,77,109,.05)');
    grad.addColorStop(1, lastV >= 0 ? 'rgba(34,211,138,.02)' : 'rgba(255,77,109,.38)');
    ctx.beginPath();
    points.forEach((p, i) => { const x = X(p[0]), y = Y(p[1]); if (i) { ctx.lineTo(x, Y(points[i - 1][1])); ctx.lineTo(x, y); } else ctx.moveTo(x, y); });
    ctx.lineTo(X(x1), Y(0));
    ctx.lineTo(X(x0), Y(0));
    ctx.closePath();
    ctx.fillStyle = grad;
    ctx.fill();

    ctx.beginPath();
    points.forEach((p, i) => { const x = X(p[0]), y = Y(p[1]); if (i) { ctx.lineTo(x, Y(points[i - 1][1])); ctx.lineTo(x, y); } else ctx.moveTo(x, y); });
    ctx.strokeStyle = col;
    ctx.lineWidth = 2.2;
    ctx.lineJoin = 'round';
    ctx.shadowColor = col;
    ctx.shadowBlur = 8;
    ctx.stroke();
    ctx.shadowBlur = 0;

    const ex = X(points[points.length - 1][0]), ey = Y(lastV);
    ctx.fillStyle = col;
    ctx.beginPath(); ctx.arc(ex, ey, 4, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = '#0b1230'; ctx.lineWidth = 2; ctx.stroke();
    tag(ctx, K.fmtR(lastV, 1), Math.min(ex + 6, w - 44), K.clamp(ey - 14, 10, h - 26), col, '#06140d');
  }

  K.CandleChart = CandleChart;
  K.drawEquity = drawEquity;
})();
