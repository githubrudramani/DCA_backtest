/*
 * DCA backtest engine (browser + Node). Mirrors dca/engine.py.
 *
 * Every schedule invests the same budget per year.
 *  - Monthly day D (1-31): first trading day on/after D in that month, else the month's last trading day.
 *  - Monthly last day; split-month (e.g. 3+23: monthly budget split across those days).
 *  - Weekly / Biweekly (A and B phases) on a weekday: that day or the next trading day. Daily.
 * Metrics: ROI %, IRR % (annualised money-weighted return), worst underwater %.
 */
(function (root) {
  "use strict";
  const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri"];
  const DAY_MS = 86400000;
  const ANCHOR_MONDAY = Date.UTC(2000, 0, 3) / DAY_MS; // day number of Monday 2000-01-03

  // ─── dates ────────────────────────────────────────────────────────────────
  function dayNum(iso) { const [y, m, d] = iso.split("-").map(Number); return Date.UTC(y, m - 1, d) / DAY_MS; }
  function iso(dn) { return new Date(dn * DAY_MS).toISOString().slice(0, 10); }
  function addMonths(dn, months) {
    // like pandas DateOffset(months=n): same day of month, clipped to the month's end
    const d = new Date(dn * DAY_MS);
    const y = d.getUTCFullYear(), m = d.getUTCMonth() + months, day = d.getUTCDate();
    const last = new Date(Date.UTC(y, m + 1, 0)).getUTCDate();
    return Date.UTC(y, m, Math.min(day, last)) / DAY_MS;
  }
  function lowerBound(arr, x, lo = 0, hi = arr.length) { // first index with arr[i] >= x
    while (lo < hi) { const mid = (lo + hi) >> 1; if (arr[mid] < x) lo = mid + 1; else hi = mid; }
    return lo;
  }
  function upperBound(arr, x, lo = 0, hi = arr.length) { // first index with arr[i] > x
    while (lo < hi) { const mid = (lo + hi) >> 1; if (arr[mid] <= x) lo = mid + 1; else hi = mid; }
    return lo;
  }

  // ─── series ───────────────────────────────────────────────────────────────
  /** raw: {ticker, d: delta-encoded day numbers, c: closes} -> prepared series */
  function prepare(raw) {
    const n = raw.c.length, days = new Int32Array(n), px = new Float64Array(n);
    let acc = 0;
    for (let i = 0; i < n; i++) { acc += raw.d[i]; days[i] = acc; px[i] = raw.c[i]; }
    return withCalendar(raw.ticker, days, px);
  }
  function withCalendar(ticker, days, px) {
    const n = days.length, ym = new Int32Array(n), dom = new Int8Array(n);
    for (let i = 0; i < n; i++) {
      const d = new Date(days[i] * DAY_MS);
      ym[i] = d.getUTCFullYear() * 12 + d.getUTCMonth(); dom[i] = d.getUTCDate();
    }
    return { ticker, days, px, ym, dom, n };
  }
  function slice(S, i0, i1) { // inclusive
    return withCalendar(S.ticker, S.days.slice(i0, i1 + 1), S.px.slice(i0, i1 + 1));
  }

  // ─── schedules ────────────────────────────────────────────────────────────
  function monthBounds(S) {
    const b = [0];
    for (let i = 1; i < S.n; i++) if (S.ym[i] !== S.ym[i - 1]) b.push(i);
    b.push(S.n);
    return b;
  }
  function monthlyDayPositions(S, day, bounds) {
    const out = new Int32Array(bounds.length - 1);
    for (let k = 0; k < bounds.length - 1; k++) {
      const lo = bounds[k], hi = bounds[k + 1];
      let j = lo; while (j < hi && S.dom[j] < day) j++;
      out[k] = j < hi ? j : hi - 1;
    }
    return out;
  }
  function weekdayPositions(S, weekday, every = 1, phase = 0) {
    const wd = WEEKDAYS.indexOf(weekday), out = [];
    const firstWeek = Math.floor((S.days[0] - 7 - ANCHOR_MONDAY) / 7);
    const lastDay = S.days[S.n - 1] + 7;
    let prev = -1;
    for (let w = firstWeek; ANCHOR_MONDAY + 7 * w <= lastDay; w++) {
      if ((((w % every) + every) % every) !== phase) continue;
      const target = ANCHOR_MONDAY + 7 * w + wd;
      if (target < S.days[0]) continue;
      const p = lowerBound(S.days, target);
      if (p < S.n && p !== prev) { out.push(p); prev = p; }
    }
    return Int32Array.from(out);
  }
  function pad2(d) { return (d < 10 ? "0" : "") + d; }
  function buildSchedules(S, spec) {
    const monthAmt = spec.annualBudget / 12, out = [], bounds = monthBounds(S), cache = {};
    const mpos = (d) => (cache[d] = cache[d] || monthlyDayPositions(S, d, bounds));
    const days = [...new Set(spec.monthlyDays)].sort((a, b) => a - b);
    for (const d of days) out.push({ name: "Monthly day " + pad2(d), group: "Monthly", pos: mpos(d), amount: monthAmt });
    if (spec.monthlyLast) {
      const p = new Int32Array(bounds.length - 1);
      for (let k = 1; k < bounds.length; k++) p[k - 1] = bounds[k] - 1;
      out.push({ name: "Monthly last day", group: "Monthly", pos: p, amount: monthAmt });
    }
    for (const md of spec.multiDays || []) {
      const ds = [...new Set(md)].sort((a, b) => a - b);
      if (ds.length < 2) continue;
      const all = []; ds.forEach((d) => all.push(...mpos(d)));
      all.sort((a, b) => a - b);
      out.push({ name: "Monthly " + ds.join("+"), group: "Monthly-multi", pos: Int32Array.from(all), amount: monthAmt / ds.length });
    }
    for (const w of spec.weekly || []) out.push({ name: "Weekly " + w, group: "Weekly", pos: weekdayPositions(S, w), amount: spec.annualBudget / 52 });
    for (const w of spec.biweekly || []) {
      out.push({ name: "Biweekly " + w + " A", group: "Biweekly", pos: weekdayPositions(S, w, 2, 0), amount: spec.annualBudget / 26 });
      out.push({ name: "Biweekly " + w + " B", group: "Biweekly", pos: weekdayPositions(S, w, 2, 1), amount: spec.annualBudget / 26 });
    }
    if (spec.daily) {
      const p = new Int32Array(S.n); for (let i = 0; i < S.n; i++) p[i] = i;
      out.push({ name: "Daily", group: "Daily", pos: p, amount: spec.annualBudget / 252 });
    }
    // prefix sums of 1/price over each schedule's buys: value of any window in O(1)
    for (const sc of out) {
      const inv = new Float64Array(sc.pos.length + 1);
      for (let k = 0; k < sc.pos.length; k++) inv[k + 1] = inv[k] + 1 / S.px[sc.pos[k]];
      sc.inv = inv;
    }
    return out;
  }
  const shortName = (name) => (name.startsWith("Biweekly ") ? name.slice(0, -2) : name);

  // ─── maths ────────────────────────────────────────────────────────────────
  /** IRR % of equal buys of `amount` at S.days[pos[a..b-1]], valued `V` at day `endDay`. */
  function irr(S, sc, a, b, endDay, V) {
    const n = b - a;
    if (n <= 0 || !(V > 0)) return NaN;
    const amt = sc.amount, spent = amt * n, t = new Float64Array(n);
    let sumT = 0;
    for (let j = 0; j < n; j++) { t[j] = (endDay - S.days[sc.pos[a + j]]) / 365.25; sumT += t[j]; }
    let x = Math.log(V / spent) / Math.max(sumT / n, 1e-6);
    x = Math.max(-5, Math.min(5, x));
    for (let it = 0; it < 60; it++) {
      let f = -V, fp = 0;
      for (let j = 0; j < n; j++) { const e = amt * Math.exp(x * t[j]); f += e; fp += e * t[j]; }
      const step = fp > 0 ? f / fp : 0;
      x = Math.max(-5, Math.min(5, x - step));
      if (Math.abs(step) < 1e-10) break;
    }
    return Math.expm1(x) * 100;
  }
  function evalWindow(S, sc, i0, i1, withIrr = true) {
    const a = lowerBound(sc.pos, i0), b = upperBound(sc.pos, i1), n = b - a;
    const spent = n * sc.amount;
    const value = sc.amount * (sc.inv[b] - sc.inv[a]) * S.px[i1];
    return {
      buys: n, spent, value,
      roi: spent > 0 ? (value - spent) / spent * 100 : NaN,
      irr: withIrr ? irr(S, sc, a, b, S.days[i1], value) : NaN,
    };
  }
  function worstUnderwater(S, sc, i0, i1) {
    const a = lowerBound(sc.pos, i0), b = upperBound(sc.pos, i1);
    if (b <= a) return NaN;
    const total = b - a, need = Math.min(6, total);
    let k = a, shares = 0, spent = 0, nb = 0, worst = 0;
    for (let i = i0; i <= i1; i++) {
      while (k < b && sc.pos[k] === i) { shares += sc.amount / S.px[i]; spent += sc.amount; nb++; k++; }
      if (nb >= need && spent > 0) worst = Math.min(worst, shares * S.px[i] / spent - 1);
    }
    return worst * 100;
  }
  function median(arr) {
    const a = arr.filter((v) => v === v).sort((x, y) => x - y);
    if (!a.length) return NaN;
    const m = a.length >> 1;
    return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2;
  }
  function mean(arr) { let s = 0, n = 0; for (const v of arr) if (v === v) { s += v; n++; } return n ? s / n : NaN; }

  // ─── studies ──────────────────────────────────────────────────────────────
  function commonEnd(series, endDay) {
    let e = Math.min(...series.map((S) => S.days[S.n - 1]));
    if (endDay != null) e = Math.min(e, endDay);
    return e;
  }
  function truncate(S, E) {
    const i1 = upperBound(S.days, E) - 1;
    return i1 === S.n - 1 ? S : slice(S, 0, i1);
  }

  /** windows: [{label, years} | {label, full:true} | {label, from: 'YYYY-MM-DD'}] */
  function trailing(series, spec, windows, endDay) {
    const E = commonEnd(series, endDay), rows = [];
    for (const S0 of series) {
      const S = truncate(S0, E);
      if (S.n < 30) continue;
      const scheds = buildSchedules(S, spec), iEnd = S.n - 1;
      for (const w of windows) {
        let st;
        if (w.years) {
          st = addMonths(E, -Math.round(w.years * 12));
          if (S.days[0] > st + 7) continue;
        } else if (w.from) st = Math.max(dayNum(w.from), S.days[0]);
        else st = S.days[0];
        const i0 = lowerBound(S.days, st);
        if (i0 >= iEnd) continue;
        for (const sc of scheds) {
          const r = evalWindow(S, sc, i0, iEnd);
          r.worst_underwater = worstUnderwater(S, sc, i0, iEnd);
          rows.push(Object.assign({ ticker: S.ticker, window: w.label, schedule: sc.name, group: sc.group,
            start: iso(S.days[i0]), end: iso(S.days[iEnd]) }, r));
        }
      }
    }
    return rows;
  }

  /** Rolling windows, summarised on the fly. Returns compact summary tables. */
  function rolling(series, spec, years, stepDays, endDay, progress) {
    const E = commonEnd(series, endDay);
    const acc = {};          // window -> schedule label -> sums
    const daysAcc = {};      // window -> day -> sums
    const dayTick = {};      // window -> ticker -> day -> [sum, n]
    const freqAcc = {};      // window -> group -> sums
    const tickStats = [];    // per window, ticker, schedule: roi/irr lists
    const jobs = series.length * years.length;
    let done = 0;
    for (const S0 of series) {
      const S = truncate(S0, E), scheds = buildSchedules(S, spec), K = scheds.length;
      const labels = scheds.map((s) => shortName(s.name));
      const monthlyIdx = [], monthlyDay = [];
      scheds.forEach((s, k) => { if (s.name.startsWith("Monthly day")) { monthlyIdx.push(k); monthlyDay.push(+s.name.slice(-2)); } });
      for (const y of years) {
        const wl = y + "y", months = Math.round(y * 12);
        const lastStart = addMonths(E, -months);
        const perSched = scheds.map(() => ({ roi: [], irr: [] }));
        const A = (acc[wl] = acc[wl] || {}), D = (daysAcc[wl] = daysAcc[wl] || {}), F = (freqAcc[wl] = freqAcc[wl] || {});
        const DT = ((dayTick[wl] = dayTick[wl] || {})[S.ticker] = {});
        const roiW = new Float64Array(K), irrW = new Float64Array(K);
        for (let st = S.days[0] + 1; st <= lastStart; st += stepDays) {
          const i0 = lowerBound(S.days, st), i1 = upperBound(S.days, addMonths(st, months)) - 1;
          if (i1 <= i0) continue;
          let sIrr = 0, sRoi = 0, cnt = 0;
          for (let k = 0; k < K; k++) {
            const r = evalWindow(S, scheds[k], i0, i1);
            roiW[k] = r.roi; irrW[k] = r.irr;
            if (r.irr === r.irr) { sIrr += r.irr; sRoi += r.roi; cnt++; }
          }
          const mIrr = sIrr / cnt, mRoi = sRoi / cnt;
          for (let k = 0; k < K; k++) {
            if (!(irrW[k] === irrW[k])) continue;
            perSched[k].roi.push(roiW[k]); perSched[k].irr.push(irrW[k]);
            const a = (A[labels[k]] = A[labels[k]] || { group: scheds[k].group, irr: 0, roi: 0, irrE: 0, roiE: 0, n: 0 });
            a.irr += irrW[k]; a.roi += roiW[k]; a.irrE += irrW[k] - mIrr; a.roiE += roiW[k] - mRoi; a.n++;
            const f = (F[scheds[k].group] = F[scheds[k].group] || { irr: 0, roi: 0, irrE: 0, n: 0 });
            f.irr += irrW[k]; f.roi += roiW[k]; f.irrE += irrW[k] - mIrr; f.n++;
          }
          if (monthlyIdx.length) {
            const vals = monthlyIdx.map((k) => irrW[k]);
            const sorted = vals.slice().sort((p, q) => q - p);
            const med = median(vals);
            monthlyIdx.forEach((k, j) => {
              const d = monthlyDay[j], v = irrW[k];
              const rank = sorted.indexOf(v) + 1 + (sorted.lastIndexOf(v) - sorted.indexOf(v)) / 2; // average rank on ties
              const o = (D[d] = D[d] || { irrE: 0, roiE: 0, rank: 0, beat: 0, n: 0 });
              o.irrE += v - mIrr; o.roiE += roiW[k] - mRoi; o.rank += rank; o.beat += v > med ? 1 : 0; o.n++;
              const t = (DT[d] = DT[d] || [0, 0]); t[0] += v - mIrr; t[1]++;
            });
          }
        }
        scheds.forEach((s, k) => {
          const p = perSched[k];
          if (!p.roi.length) return;
          tickStats.push({ window: wl, ticker: S.ticker, schedule: s.name,
            median_roi: median(p.roi), median_irr: median(p.irr), worst_roi: Math.min(...p.roi), best_roi: Math.max(...p.roi),
            pct_losing: p.roi.filter((v) => v < 0).length / p.roi.length * 100, windows: p.roi.length });
        });
        done++;
        if (progress) progress(done / jobs, S.ticker + " · " + wl);
      }
    }
    const out = { schedules: [], days: [], daysByTicker: [], frequency: [], tickers: tickStats };
    for (const [w, A] of Object.entries(acc)) for (const [lab, a] of Object.entries(A))
      out.schedules.push({ window: w, schedule: lab, group: a.group, avg_irr: a.irr / a.n, avg_roi: a.roi / a.n,
        irr_edge: a.irrE / a.n, roi_edge: a.roiE / a.n, windows: a.n });
    for (const [w, D] of Object.entries(daysAcc)) for (const [d, o] of Object.entries(D))
      out.days.push({ window: w, day: +d, irr_edge: o.irrE / o.n, roi_edge: o.roiE / o.n, avg_rank: o.rank / o.n,
        beat_median_pct: o.beat / o.n * 100, windows: o.n });
    for (const [w, T] of Object.entries(dayTick)) for (const [t, D] of Object.entries(T)) for (const [d, v] of Object.entries(D))
      out.daysByTicker.push({ window: w, ticker: t, day: +d, irr_edge: v[0] / v[1] });
    for (const [w, F] of Object.entries(freqAcc)) for (const [g, f] of Object.entries(F))
      out.frequency.push({ window: w, group: g, avg_irr: f.irr / f.n, avg_roi: f.roi / f.n, irr_edge: f.irrE / f.n });
    return out;
  }

  /** Classic single-window report for one schedule (like the original script). */
  function report(series, spec, schedName, fromDay, toDay) {
    const rows = [], hist = [], annual = {};
    for (const S0 of series) {
      const i0 = lowerBound(S0.days, fromDay), i1 = upperBound(S0.days, toDay) - 1;
      if (i1 - i0 < 2) continue;
      const S = slice(S0, i0, i1);
      const sc = buildSchedules(S, spec).find((s) => s.name === schedName);
      if (!sc || !sc.pos.length) continue;
      const r = evalWindow(S, sc, 0, S.n - 1);
      const shares = sc.inv[sc.pos.length] * sc.amount;
      rows.push({ Ticker: S.ticker, Buys: r.buys, Invested: r.spent, "Value now": r.value, Profit: r.value - r.spent,
        "ROI %": r.roi, "IRR %": r.irr, "Avg cost": r.spent / shares, "Last price": S.px[S.n - 1],
        "Worst underwater %": worstUnderwater(S, sc, 0, S.n - 1), From: iso(S.days[0]), To: iso(S.days[S.n - 1]) });
      // daily value / invested, and year-end ROI
      const val = new Float64Array(S.n), inv = new Float64Array(S.n);
      let k = 0, sh = 0, sp = 0;
      const yr = {};
      for (let i = 0; i < S.n; i++) {
        while (k < sc.pos.length && sc.pos[k] === i) { sh += sc.amount / S.px[i]; sp += sc.amount; k++; }
        val[i] = sh * S.px[i]; inv[i] = sp;
        yr[Math.floor(S.ym[i] / 12)] = [val[i], sp];
      }
      annual[S.ticker] = {};
      for (const [y, [v, s]] of Object.entries(yr)) annual[S.ticker][y] = s > 0 ? (v - s) / s * 100 : NaN;
      hist.push({ ticker: S.ticker, days: S.days, val, inv });
    }
    rows.sort((a, b) => b["ROI %"] - a["ROI %"]);
    // combined portfolio on the union of dates; a ticker holds its last value between its own dates
    const allDays = [...new Set(hist.flatMap((h) => Array.from(h.days)))].sort((a, b) => a - b);
    const cv = new Float64Array(allDays.length), ci = new Float64Array(allDays.length);
    for (const h of hist) {
      let j = 0, lv = 0, li = 0;
      for (let i = 0; i < allDays.length; i++) {
        while (j < h.days.length && h.days[j] <= allDays[i]) { lv = h.val[j]; li = h.inv[j]; j++; }
        cv[i] += lv; ci[i] += li;
      }
    }
    const comb = {};
    for (let i = 0; i < allDays.length; i++) comb[new Date(allDays[i] * DAY_MS).getUTCFullYear()] = [cv[i], ci[i]];
    annual.COMBINED = {};
    for (const [y, [v, s]] of Object.entries(comb)) annual.COMBINED[y] = s > 0 ? (v - s) / s * 100 : NaN;
    return { rows, annual, combined: { days: allDays, value: cv, invested: ci } };
  }

  // ─── parsing helpers ──────────────────────────────────────────────────────
  function parseDays(text) {
    const s = new Set();
    for (const part of String(text).replace(/\s/g, "").split(",")) {
      if (!part) continue;
      if (part.includes("-")) { const [a, b] = part.split("-").map(Number); for (let d = a; d <= b; d++) s.add(d); }
      else s.add(Number(part));
    }
    return [...s].filter((d) => d >= 1 && d <= 31).sort((a, b) => a - b);
  }
  function parseMulti(text) {
    const out = [];
    for (const g of String(text).replace(/,/g, ";").split(";")) {
      const ds = [...new Set(g.split("+").map((x) => x.trim()).filter(Boolean).map(Number))].sort((a, b) => a - b);
      if (ds.length >= 2 && ds.every((d) => d >= 1 && d <= 31)) out.push(ds);
    }
    return out;
  }

  const api = { WEEKDAYS, dayNum, iso, addMonths, prepare, withCalendar, buildSchedules, evalWindow, irr,
    worstUnderwater, trailing, rolling, report, parseDays, parseMulti, shortName, median, mean };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.DCA = api;
})(typeof self !== "undefined" ? self : this);
