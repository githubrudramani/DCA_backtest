/* DCA Backtester — page logic. The maths lives in engine.js (run in worker.js). */
(function () {
  "use strict";
  const WD = ["Mon", "Tue", "Wed", "Thu", "Fri"];
  const TRAIL_OPTS = ["1y", "2y", "3y", "5y", "7y", "10y", "15y", "20y", "Full"];
  const ROLL_OPTS = [1, 2, 3, 5, 7, 10, 15];
  const DEF = { excluded: [], monthly: 100, yourDay: 3, days: "1-31", last: true, multi: "3+23; 1+15",
    weekly: WD.slice(), biweekly: WD.slice(), daily: true, trailing: ["2y", "3y", "5y", "10y", "Full"],
    sinceOn: false, since: "2012-03-03", rolling: [2, 3, 5, 10], step: 14 };
  const KEY = "dca-backtester-settings-v1";
  const $ = (id) => document.getElementById(id);
  const el = (tag, props = {}, ...kids) => {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(props)) {
      if (k === "class") e.className = v; else if (k === "text") e.textContent = v;
      else if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else e.setAttribute(k, v);
    }
    kids.flat().forEach((c) => c != null && e.append(c));
    return e;
  };

  // ─── formatting ─────────────────────────────────────────────────────────
  const ord = (n) => { n = Math.round(n); const t = n % 100 >= 11 && n % 100 <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" })[n % 10] || "th"; return n + t; };
  const num = (v, d = 1) => (v === v && v != null ? v.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d }) : "—");
  const pct = (v, d = 1) => (v === v && v != null ? num(v, d) + "%" : "—");
  const pp = (v, d = 2) => (v === v && v != null ? (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(d) + " pp" : "—");
  const usd = (v) => (v === v && v != null ? "$" + Math.round(v).toLocaleString("en-US") : "—");
  const tone = (v) => (v > 0 ? "good" : v < 0 ? "bad" : "");
  const wSort = (w) => (/^\d+(\.\d+)?y$/.test(w) ? parseFloat(w) : 1e9);
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();

  // ─── state ──────────────────────────────────────────────────────────────
  let manifest = null, settings = load(), R = null, report = null, runId = 0;
  const ui = { sumWin: null, dayWin: null, freqWin: null, rankPeriod: null, rankWin: null, rankSched: null, rvPeriod: null };
  const charts = {};

  function load() {
    try { return Object.assign({}, DEF, JSON.parse(localStorage.getItem(KEY) || "{}")); } catch (e) { return Object.assign({}, DEF); }
  }
  function save() { try { localStorage.setItem(KEY, JSON.stringify(settings)); } catch (e) { /* private mode */ } }

  // ─── worker ─────────────────────────────────────────────────────────────
  let worker = null;
  const pending = {};
  function call(msg, onProgress) {
    const id = ++runId;
    return new Promise((resolve, reject) => {
      msg.id = id;
      if (!worker) {
        try { worker = new Worker("worker.js"); } catch (e) { worker = null; }
        if (worker) worker.onmessage = (e) => {
          const m = e.data, p = pending[m.id];
          if (!p) return;
          if (m.type === "progress") p.onProgress && p.onProgress(m.p, m.msg);
          else { delete pending[m.id]; m.type === "error" ? p.reject(new Error(m.msg)) : p.resolve(m); }
        };
      }
      if (!worker) return reject(new Error("This browser can't run the backtest (Web Workers unavailable)."));
      pending[id] = { resolve, reject, onProgress };
      worker.postMessage(msg);
    });
  }

  // ─── controls ───────────────────────────────────────────────────────────
  function chips(container, options, isOn, toggle, label = String, extraClass = () => "") {
    container.replaceChildren(...options.map((o) => el("button", { type: "button", class: "chip " + (isOn(o) ? "on " : "") + extraClass(o),
      "aria-pressed": String(isOn(o)), text: label(o), onclick: (e) => { toggle(o); e.currentTarget.classList.toggle("on"); e.currentTarget.setAttribute("aria-pressed", String(isOn(o))); } })));
  }
  function seg(container, options, current, pick, label = String) {
    container.replaceChildren(...options.map((o) => el("button", { type: "button", class: o === current ? "on" : "", text: label(o), onclick: () => pick(o) })));
  }
  const toggleIn = (arr, v) => { const i = arr.indexOf(v); i >= 0 ? arr.splice(i, 1) : arr.push(v); };

  function renderForm() {
    const tick = manifest.tickers.map((t) => t.ticker);
    chips($("tickers"), tick, (t) => !settings.excluded.includes(t), (t) => toggleIn(settings.excluded, t), String,
      (t) => (manifest.tickers.find((x) => x.ticker === t).stale ? "stale" : ""));
    $("monthly").value = settings.monthly; $("yourDay").value = settings.yourDay; $("days").value = settings.days;
    $("last").checked = settings.last; $("multi").value = settings.multi; $("daily").checked = settings.daily;
    chips($("weekly"), WD, (w) => settings.weekly.includes(w), (w) => toggleIn(settings.weekly, w));
    chips($("biweekly"), WD, (w) => settings.biweekly.includes(w), (w) => toggleIn(settings.biweekly, w));
    chips($("trailing"), TRAIL_OPTS, (w) => settings.trailing.includes(w), (w) => toggleIn(settings.trailing, w));
    chips($("rolling"), ROLL_OPTS, (y) => settings.rolling.includes(y), (y) => toggleIn(settings.rolling, y), (y) => y + "y");
    $("sinceOn").checked = settings.sinceOn; $("since").value = settings.since; $("step").value = settings.step;
  }
  function readForm() {
    const n = (id, d, lo, hi) => { const v = Number($(id).value); return v === v ? Math.min(hi, Math.max(lo, v)) : d; };
    settings.monthly = n("monthly", 100, 1, 1e9);
    settings.yourDay = Math.round(n("yourDay", 3, 1, 31));
    settings.days = $("days").value.trim() || "1-31";
    settings.last = $("last").checked; settings.multi = $("multi").value; settings.daily = $("daily").checked;
    settings.sinceOn = $("sinceOn").checked; settings.since = $("since").value || DEF.since;
    settings.step = Math.round(n("step", 14, 7, 90));
    save();
  }
  function specFrom(s) {
    const days = DCA.parseDays(s.days);
    if (!days.includes(s.yourDay)) days.push(s.yourDay);
    return { annualBudget: s.monthly * 12, monthlyDays: days.sort((a, b) => a - b), monthlyLast: s.last,
      multiDays: DCA.parseMulti(s.multi), weekly: WD.filter((w) => s.weekly.includes(w)),
      biweekly: WD.filter((w) => s.biweekly.includes(w)), daily: s.daily };
  }

  // ─── run ────────────────────────────────────────────────────────────────
  async function run() {
    readForm();
    const tickers = manifest.tickers.map((t) => t.ticker).filter((t) => !settings.excluded.includes(t));
    if (!tickers.length) { alert("Select at least one ticker."); return; }
    const spec = specFrom(settings);
    const windows = TRAIL_OPTS.filter((w) => settings.trailing.includes(w))
      .map((w) => (w === "Full" ? { label: "Full", full: true } : { label: w, years: parseFloat(w) }));
    if (settings.sinceOn) windows.push({ label: "Since " + settings.since, from: settings.since });
    const years = ROLL_OPTS.filter((y) => settings.rolling.includes(y));
    const btn = $("run"), bar = $("progress");
    btn.disabled = true; btn.textContent = "Running…"; bar.hidden = false;
    setProgress(0.01, "Loading prices…");
    try {
      const res = await call({ cmd: "run", tickers, spec, windows, rolling: { years, step: settings.step } }, setProgress);
      R = { trailing: res.trailing, rolling: res.rolling, spec, tickers, windows: windows.map((w) => w.label),
        years: years.map((y) => y + "y"), yourName: "Monthly day " + String(settings.yourDay).padStart(2, "0"), yourDay: settings.yourDay };
      const rw = R.years;
      if (!rw.includes(ui.sumWin)) ui.sumWin = rw.includes("5y") ? "5y" : rw[0] || null;
      ui.dayWin = ui.freqWin = ui.rankWin = ui.sumWin;
      ui.rankPeriod = R.windows.includes("10y") ? "10y" : R.windows[0];
      ui.rvPeriod = R.windows.includes("Full") ? "Full" : R.windows[0];
      ui.rankSched = R.yourName;
      $("summary").hidden = false; $("tabs").hidden = false;
      $("rep-sched").replaceChildren();  // report follows "your day" after each run
      renderAll();
      showTab(ui.tab || "day");
      await runReport(true);
    } catch (e) {
      alert("Backtest failed: " + e.message);
    } finally {
      btn.disabled = false; btn.textContent = "Run backtest"; bar.hidden = true;
      if (window.matchMedia("(max-width: 960px)").matches) collapseSettings(true);
    }
  }
  function setProgress(p, msg) {
    $("progress").firstElementChild.style.width = Math.round(p * 100) + "%";
    $("progress").lastElementChild.textContent = msg || "";
  }

  // ─── tables & charts ────────────────────────────────────────────────────
  function table(t, cols, rows, opts = {}) {
    const state = t._sort || (t._sort = { key: opts.sortKey || null, dir: opts.sortDir || -1 });
    let data = rows.slice();
    if (state.key) {
      data.sort((a, b) => {
        const x = a[state.key], y = b[state.key];
        if (typeof x === "string" || typeof y === "string") return String(x).localeCompare(String(y)) * state.dir;
        return ((x === x ? x : -Infinity) - (y === y ? y : -Infinity)) * state.dir;
      });
    }
    const head = el("tr", {}, cols.map((c) => el("th", { class: c.l ? "l" : "", title: c.title || "Sort", text: c.label + (state.key === c.key ? (state.dir > 0 ? " ▲" : " ▼") : ""),
      onclick: () => { state.dir = state.key === c.key ? -state.dir : -1; state.key = c.key; table(t, cols, rows, opts); } })));
    const body = data.map((r) => el("tr", { class: opts.rowClass ? opts.rowClass(r) : "" }, cols.map((c) => {
      const v = r[c.key];
      const td = el("td", { class: [c.l ? "l" : "", c.tone ? tone(v) : ""].join(" "), text: c.fmt ? c.fmt(v, r) : v == null ? "—" : String(v) });
      if (c.bg) td.style.background = c.bg(v);
      return td;
    })));
    t.replaceChildren(el("thead", {}, head), el("tbody", {}, body));
  }
  function chart(id, config) {
    if (typeof Chart === "undefined") return;
    if (charts[id]) charts[id].destroy();
    Chart.defaults.color = css("--muted"); Chart.defaults.borderColor = css("--line");
    Chart.defaults.font.family = css("--font"); Chart.defaults.animation = false;
    charts[id] = new Chart($(id), Object.assign({ options: {} }, config));
  }
  function heatBg(v, maxAbs) {
    if (!(v === v) || !maxAbs) return "";
    const a = Math.min(1, Math.abs(v) / maxAbs) * 0.55;
    return v >= 0 ? `rgba(42,157,143,${a})` : `rgba(196,78,82,${a})`;
  }

  // ─── renderers ──────────────────────────────────────────────────────────
  function renderAll() { renderSummary(); renderDay(); renderFreq(); renderRank(); renderRV(); renderReportControls(); renderDownloads(); }

  function daysFor(w) { return R.rolling ? R.rolling.days.filter((d) => d.window === w).sort((a, b) => a.day - b.day) : []; }

  function renderSummary() {
    const has = R.rolling && R.rolling.days.length && ui.sumWin;
    seg($("sum-window"), R.years, ui.sumWin, (w) => { ui.sumWin = w; renderSummary(); }, (w) => w + " windows");
    if (!has) {
      ["c-best", "c-worst", "c-your", "c-top"].forEach((i) => ($(i).textContent = "—"));
      $("sum-text").textContent = "Add monthly days and at least one rolling window length to see which day did best.";
      return;
    }
    const d = daysFor(ui.sumWin).slice().sort((a, b) => b.irr_edge - a.irr_edge);
    const best = d[0], worst = d[d.length - 1], yi = d.findIndex((x) => x.day === R.yourDay), y = d[yi];
    $("c-best").textContent = ord(best.day);
    $("c-best-n").textContent = `${pp(best.irr_edge)} a year vs the average schedule; beat the median day in ${Math.round(best.beat_median_pct)}% of windows`;
    $("c-worst").textContent = ord(worst.day);
    $("c-worst-n").textContent = `${pp(worst.irr_edge)} a year vs the average schedule`;
    $("c-your-l").textContent = `Your day (${ord(R.yourDay)})`;
    $("c-your").textContent = y ? `#${yi + 1} of ${d.length}` : "—";
    $("c-your-n").textContent = y ? `${pp(y.irr_edge)} a year vs the average schedule` : "";
    const sc = R.rolling.schedules.filter((s) => s.window === ui.sumWin).sort((a, b) => b.irr_edge - a.irr_edge);
    $("c-top").textContent = sc[0] ? sc[0].schedule : "—";
    $("c-top-n").textContent = sc[0] ? `${pp(sc[0].irr_edge)} a year, out of ${sc.length} schedules` : "";
    const fr = R.rolling.frequency.filter((f) => f.window === ui.sumWin && f.group !== "Monthly-multi").map((f) => f.avg_irr);
    const gap = fr.length > 1 ? Math.max(...fr) - Math.min(...fr) : NaN;
    $("sum-text").textContent = `Across ${ui.sumWin} rolling windows on ${R.tickers.length} ticker${R.tickers.length > 1 ? "s" : ""}, buying monthly on the ${ord(best.day)} earned ${pp(best.irr_edge)} a year more than the average schedule, and the ${ord(worst.day)} did worst.` +
      (y ? ` Your ${ord(R.yourDay)} ranked #${yi + 1} of ${d.length}.` : "") +
      (gap === gap ? ` Buying monthly, every 2 weeks, weekly or daily differed by at most ${Math.abs(gap).toFixed(2)} pp a year.` : "") +
      " Timing edges are small next to the choice of ticker.";
  }

  function renderDay() {
    if (!R.rolling || !R.rolling.days.length) { $("t-days").replaceChildren(); return; }
    seg($("day-window"), R.years, ui.dayWin, (w) => { ui.dayWin = w; renderDay(); }, (w) => w);
    const d = daysFor(ui.dayWin);
    chart("ch-day", { type: "bar", data: { labels: d.map((x) => x.day), datasets: [{ data: d.map((x) => x.irr_edge),
      backgroundColor: d.map((x) => (x.day === R.yourDay ? css("--yours") : x.irr_edge >= 0 ? css("--good") : css("--muted-bar"))) }] },
      options: { maintainAspectRatio: false, plugins: { legend: { display: false }, tooltip: { callbacks: {
        title: (it) => ord(+it[0].label) + " of the month",
        label: (it) => { const x = d[it.dataIndex]; return [`${pp(x.irr_edge, 3)} a year vs average`, `beat the median day in ${Math.round(x.beat_median_pct)}% of windows`, `average rank ${x.avg_rank.toFixed(1)}`, `${x.windows.toLocaleString()} windows`]; } } } },
        scales: { y: { title: { display: true, text: "pp per year" } }, x: { title: { display: true, text: "Day of month" } } } } });
    const bt = R.rolling.daysByTicker.filter((x) => x.window === ui.dayWin);
    const days = [...new Set(bt.map((x) => x.day))].sort((a, b) => a - b), ticks = R.tickers.filter((t) => bt.some((x) => x.ticker === t));
    const maxAbs = Math.max(...bt.map((x) => Math.abs(x.irr_edge)));
    const heat = $("t-heat");
    heat.replaceChildren(el("thead", {}, el("tr", {}, el("th", { class: "l", text: "Ticker" }), days.map((x) => el("th", { text: String(x) })))),
      el("tbody", {}, ticks.map((t) => el("tr", {}, el("td", { class: "l", text: t }), days.map((x) => {
        const v = (bt.find((r) => r.ticker === t && r.day === x) || {}).irr_edge;
        const td = el("td", { text: v === v && v != null ? v.toFixed(2) : "—", title: `${t}, ${ord(x)}: ${pp(v, 3)} a year` });
        td.style.background = heatBg(v, maxAbs); return td;
      })))));
    table($("t-days"), [
      { key: "day", label: "Day", fmt: ord, l: true },
      { key: "irr_edge", label: "Annual return vs average", fmt: (v) => pp(v, 3), tone: true },
      { key: "roi_edge", label: "ROI vs average", fmt: (v) => pp(v, 2), tone: true },
      { key: "avg_rank", label: "Average rank", fmt: (v) => num(v, 1) },
      { key: "beat_median_pct", label: "Beat median day", fmt: (v) => pct(v, 0) },
      { key: "windows", label: "Windows", fmt: (v) => v.toLocaleString() },
    ], d, { sortKey: "irr_edge", rowClass: (r) => (r.day === R.yourDay ? "yours" : "") });
  }

  function renderFreq() {
    if (!R.rolling) return;
    seg($("freq-window"), R.years, ui.freqWin, (w) => { ui.freqWin = w; renderFreq(); }, (w) => w);
    const fr = R.rolling.frequency.filter((f) => f.window === ui.freqWin)
      .map((f) => Object.assign({}, f, { label: { Monthly: "Monthly (avg of days)", "Monthly-multi": "Split-month (avg)", Biweekly: "Every 2 weeks (avg)", Weekly: "Weekly (avg)", Daily: "Daily" }[f.group] || f.group }));
    table($("t-freq"), [
      { key: "label", label: "Frequency", l: true },
      { key: "avg_irr", label: "Avg annual return", fmt: (v) => pct(v, 2) },
      { key: "irr_edge", label: "vs average", fmt: (v) => pp(v, 3), tone: true },
      { key: "avg_roi", label: "Avg ROI", fmt: (v) => pct(v, 1) },
    ], fr, { sortKey: "irr_edge" });
    const sc = R.rolling.schedules.filter((s) => s.window === ui.freqWin);
    table($("t-sched"), [
      { key: "schedule", label: "Schedule", l: true },
      { key: "group", label: "Type", l: true },
      { key: "avg_irr", label: "Avg annual return", fmt: (v) => pct(v, 2) },
      { key: "irr_edge", label: "vs average", fmt: (v) => pp(v, 3), tone: true },
      { key: "avg_roi", label: "Avg ROI", fmt: (v) => pct(v, 1) },
    ], sc, { sortKey: "irr_edge", rowClass: (r) => (r.schedule === R.yourName ? "yours" : "") });
    const get = (g, w) => { const r = sc.find((s) => s.schedule === g + " " + w); return r ? r.irr_edge : null; };
    chart("ch-week", { type: "bar", data: { labels: WD, datasets: [
      { label: "Weekly", data: WD.map((w) => get("Weekly", w)), backgroundColor: css("--good") },
      { label: "Every 2 weeks", data: WD.map((w) => get("Biweekly", w)), backgroundColor: "#457b9d" }] },
      options: { maintainAspectRatio: false, plugins: { tooltip: { callbacks: { label: (it) => `${it.dataset.label}: ${pp(it.raw, 3)} a year` } } },
        scales: { y: { title: { display: true, text: "pp per year vs average" } } } } });
  }

  function scheduleNames() { return [...new Set(R.trailing.map((r) => r.schedule))]; }

  function renderRank() {
    const names = scheduleNames();
    if (!names.includes(ui.rankSched)) ui.rankSched = names[0];
    const sel = $("rank-sched");
    sel.replaceChildren(...names.map((n) => el("option", { value: n, text: n })));
    sel.value = ui.rankSched; sel.onchange = () => { ui.rankSched = sel.value; renderRank(); };
    seg($("rank-period"), R.windows, ui.rankPeriod, (w) => { ui.rankPeriod = w; renderRank(); }, (w) => (w === "Full" ? "Full history" : w));
    const rows = R.trailing.filter((r) => r.schedule === ui.rankSched && r.window === ui.rankPeriod).sort((a, b) => b.roi - a.roi);
    const bestBy = {};
    R.trailing.filter((r) => r.window === ui.rankPeriod).forEach((r) => { if (!bestBy[r.ticker] || r.irr > bestBy[r.ticker].irr) bestBy[r.ticker] = r; });
    rows.forEach((r, i) => { r.rank = i + 1; r.best = bestBy[r.ticker] ? bestBy[r.ticker].schedule : "—"; });
    $("rank-note").textContent = rows.length ? `${ui.rankSched}, period ending ${rows[0].end}. Tickers younger than the period are left out. "Best schedule here" changes with the end date, so treat it as noise.` : "No ticker has enough history for this period.";
    table($("t-rank"), [
      { key: "rank", label: "#" }, { key: "ticker", label: "Ticker", l: true }, { key: "start", label: "From", l: true },
      { key: "buys", label: "Buys" }, { key: "spent", label: "Invested", fmt: usd }, { key: "value", label: "Value now", fmt: usd },
      { key: "roi", label: "ROI", fmt: (v) => pct(v, 1) }, { key: "irr", label: "Annual return", fmt: (v) => pct(v, 1) },
      { key: "worst_underwater", label: "Worst underwater", fmt: (v) => pct(v, 1), title: "Lowest the account fell below money invested so far (after 6 buys)" },
      { key: "best", label: "Best schedule here", l: true },
    ], rows, { sortKey: "roi" });
    chart("ch-rank", { type: "bar", data: { labels: rows.map((r) => r.ticker), datasets: [{ data: rows.map((r) => r.roi), backgroundColor: css("--good") }] },
      options: { maintainAspectRatio: false, plugins: { legend: { display: false }, tooltip: { callbacks: { label: (it) => `ROI ${pct(it.raw, 1)} · ${usd(rows[it.dataIndex].value)}` } } },
        scales: { y: { title: { display: true, text: "ROI %" } } } } });
    if (R.rolling && R.years.length) {
      seg($("rank-window"), R.years, ui.rankWin, (w) => { ui.rankWin = w; renderRank(); }, (w) => w);
      const st = R.rolling.tickers.filter((t) => t.window === ui.rankWin && t.schedule === ui.rankSched)
        .sort((a, b) => b.median_roi - a.median_roi).map((t, i) => Object.assign({ rank: i + 1 }, t));
      table($("t-rank-roll"), [
        { key: "rank", label: "#" }, { key: "ticker", label: "Ticker", l: true },
        { key: "median_roi", label: "Median ROI", fmt: (v) => pct(v, 1) }, { key: "median_irr", label: "Median annual return", fmt: (v) => pct(v, 1) },
        { key: "worst_roi", label: "Worst ROI", fmt: (v) => pct(v, 1), tone: true }, { key: "best_roi", label: "Best ROI", fmt: (v) => pct(v, 1) },
        { key: "pct_losing", label: "Windows at a loss", fmt: (v) => pct(v, 1) }, { key: "windows", label: "Windows" },
      ], st, { sortKey: "median_roi" });
    }
  }

  function renderRV() {
    seg($("rv-period"), R.windows, ui.rvPeriod, (w) => { ui.rvPeriod = w; renderRV(); }, (w) => (w === "Full" ? "Full history" : w));
    const m = R.trailing.filter((r) => r.window === ui.rvPeriod && r.schedule.startsWith("Monthly day"));
    const byT = {};
    m.forEach((r) => (byT[r.ticker] = byT[r.ticker] || []).push(r));
    const acc = {};
    for (const rs of Object.values(byT)) {
      const roiS = rs.slice().sort((a, b) => b.roi - a.roi), irrS = rs.slice().sort((a, b) => b.irr - a.irr);
      rs.forEach((r) => {
        const d = +r.schedule.slice(-2), o = (acc[d] = acc[d] || { roi: 0, irr: 0, n: 0 });
        o.roi += roiS.indexOf(r) + 1; o.irr += irrS.indexOf(r) + 1; o.n++;
      });
    }
    const days = Object.keys(acc).map(Number).sort((a, b) => a - b);
    chart("ch-rv", { type: "line", data: { labels: days, datasets: [
      { label: "Rank by ROI", data: days.map((d) => acc[d].roi / acc[d].n), borderColor: "#457b9d", backgroundColor: "#457b9d", tension: 0 },
      { label: "Rank by annual return", data: days.map((d) => acc[d].irr / acc[d].n), borderColor: css("--yours"), backgroundColor: css("--yours"), tension: 0 }] },
      options: { maintainAspectRatio: false, plugins: { tooltip: { callbacks: { title: (it) => ord(+it[0].label) + " of the month", label: (it) => `${it.dataset.label}: ${it.raw.toFixed(1)}` } } },
        scales: { y: { reverse: true, title: { display: true, text: "Average rank (1 = best)" } }, x: { title: { display: true, text: "Day of month" } } } } });
  }

  function renderReportControls() {
    const names = scheduleNames(), sel = $("rep-sched");
    const keep = sel.value && names.includes(sel.value) ? sel.value : R.yourName;
    sel.replaceChildren(...names.map((n) => el("option", { value: n, text: n })));
    sel.value = names.includes(keep) ? keep : names[0];
    const first = Math.min(...manifest.tickers.filter((t) => R.tickers.includes(t.ticker)).map((t) => DCA.dayNum(t.first)));
    const last = Math.min(...manifest.tickers.filter((t) => R.tickers.includes(t.ticker)).map((t) => DCA.dayNum(t.last)));
    if (!$("rep-from").value) $("rep-from").value = DCA.iso(first);
    $("rep-to").value = DCA.iso(last);
  }
  async function runReport(silent) {
    if (!R) return;
    const btn = $("rep-run"); btn.disabled = true;
    try {
      const r = await call({ cmd: "report", tickers: R.tickers, spec: R.spec, schedule: $("rep-sched").value, from: $("rep-from").value, to: $("rep-to").value });
      report = Object.assign({ schedule: $("rep-sched").value }, r);
      renderReport();
    } catch (e) { if (!silent) alert(e.message); } finally { btn.disabled = false; }
  }
  function renderReport() {
    const rows = report.rows;
    const inv = rows.reduce((s, r) => s + r.Invested, 0), val = rows.reduce((s, r) => s + r["Value now"], 0);
    $("rep-cards").replaceChildren(
      card("Total invested", usd(inv), `${rows.length} tickers, ${report.schedule}`),
      card("Total value", usd(val), ""),
      card("Total profit", usd(val - inv), inv ? pct((val / inv - 1) * 100, 1) + " ROI" : ""));
    table($("t-rep"), [
      { key: "Ticker", label: "Ticker", l: true }, { key: "Buys", label: "Buys" }, { key: "Invested", label: "Invested", fmt: usd },
      { key: "Value now", label: "Value now", fmt: usd }, { key: "Profit", label: "Profit", fmt: usd },
      { key: "ROI %", label: "ROI", fmt: (v) => pct(v, 1) }, { key: "IRR %", label: "Annual return", fmt: (v) => pct(v, 1) },
      { key: "Avg cost", label: "Avg cost", fmt: (v) => num(v, 2) }, { key: "Last price", label: "Last price", fmt: (v) => num(v, 2) },
      { key: "Worst underwater %", label: "Worst underwater", fmt: (v) => pct(v, 1) }, { key: "From", label: "From", l: true }, { key: "To", label: "To", l: true },
    ], rows, { sortKey: "ROI %" });
    drawReportChart();
    const years = [...new Set(Object.values(report.annual).flatMap((o) => Object.keys(o)))].map(Number).sort((a, b) => a - b);
    const cols = Object.keys(report.annual);
    const maxAbs = 300;
    $("t-annual").replaceChildren(el("thead", {}, el("tr", {}, el("th", { class: "l", text: "Year" }), cols.map((c) => el("th", { text: c })))),
      el("tbody", {}, years.map((y) => el("tr", {}, el("td", { class: "l", text: String(y) }), cols.map((c) => {
        const v = report.annual[c][y], td = el("td", { text: v === v && v != null ? num(v, 1) : "–" });
        td.style.background = heatBg(Math.sign(v) * Math.min(Math.abs(v), maxAbs), maxAbs); return td;
      })))));
  }
  function drawReportChart() {
    if (!report) return;
    const c = report.combined, labels = c.days.map(DCA.iso);
    chart("ch-rep", { type: "line", data: { labels, datasets: [
      { label: "Portfolio value", data: c.value, borderColor: css("--good"), backgroundColor: css("--good"), pointRadius: 0, borderWidth: 2, tension: 0 },
      { label: "Money invested", data: c.invested, borderColor: css("--muted-bar"), backgroundColor: css("--muted-bar"), pointRadius: 0, borderDash: [5, 4], borderWidth: 2, tension: 0 }] },
      options: { maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
        plugins: { tooltip: { callbacks: { label: (it) => `${it.dataset.label}: ${usd(it.raw)}` } } },
        scales: { x: { ticks: { maxTicksLimit: 8, maxRotation: 0 } }, y: { type: $("rep-log").checked ? "logarithmic" : "linear", ticks: { callback: (v) => usd(v) } } } } });
  }
  function card(l, big, note) {
    return el("div", { class: "card" }, el("div", { class: "lab", text: l }), el("div", { class: "big", text: big }), el("div", { class: "note", text: note }));
  }

  // ─── downloads ──────────────────────────────────────────────────────────
  function csv(rows) {
    if (!rows || !rows.length) return "";
    const cols = Object.keys(rows[0]);
    const esc = (v) => { const s = v == null || v !== v ? "" : String(v); return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s; };
    return [cols.join(","), ...rows.map((r) => cols.map((c) => esc(r[c])).join(","))].join("\n");
  }
  function renderDownloads() {
    const items = [["Trailing periods — every ticker × schedule × period", () => R.trailing, "trailing_all.csv"]];
    if (R.rolling) items.push(
      ["Rolling — best day of month", () => R.rolling.days, "rolling_days.csv"],
      ["Rolling — best day per ticker", () => R.rolling.daysByTicker, "rolling_days_by_ticker.csv"],
      ["Rolling — every schedule", () => R.rolling.schedules, "rolling_schedules.csv"],
      ["Rolling — frequency", () => R.rolling.frequency, "rolling_frequency.csv"],
      ["Rolling — ticker stats per schedule", () => R.rolling.tickers, "rolling_tickers.csv"]);
    items.push(["Schedule report", () => (report ? report.rows : []), "report.csv"]);
    $("dl").replaceChildren(...items.map(([label, get, name]) => el("button", { type: "button", text: "⬇ " + label, onclick: () => {
      const blob = new Blob([csv(get())], { type: "text/csv" }), a = el("a", { href: URL.createObjectURL(blob), download: name });
      document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    } })));
  }

  // ─── tabs, layout ───────────────────────────────────────────────────────
  function showTab(name) {
    ui.tab = name;
    if (!R) return;
    document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === name));
    document.querySelectorAll(".tab").forEach((s) => (s.hidden = s.id !== "tab-" + name));
    Object.values(charts).forEach((c) => c.resize());
    try { history.replaceState(null, "", "#" + name); } catch (e) { /* ignore */ }
  }
  function collapseSettings(c) {
    $("settings").classList.toggle("collapsed", c);
    $("toggle-settings").setAttribute("aria-expanded", String(!c));
  }

  // ─── boot ───────────────────────────────────────────────────────────────
  async function boot() {
    document.querySelectorAll("#tabs button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
    $("form").addEventListener("submit", (e) => { e.preventDefault(); run(); });
    $("reset").addEventListener("click", () => { settings = JSON.parse(JSON.stringify(DEF)); save(); renderForm(); run(); });
    $("rep-run").addEventListener("click", () => runReport(false));
    $("rep-log").addEventListener("change", drawReportChart);
    $("toggle-settings").addEventListener("click", () => collapseSettings(!$("settings").classList.contains("collapsed")));
    if (window.matchMedia("(max-width: 960px)").matches) collapseSettings(true);
    try {
      const r = await fetch("data/manifest.json", { cache: "no-cache" });
      manifest = await r.json();
    } catch (e) {
      $("data-status").textContent = "Could not load price data. The daily update may not have run yet.";
      return;
    }
    const lastClose = manifest.tickers.map((t) => t.last).sort()[0];
    const upd = new Date(manifest.updated.replace("Z", ":00Z"));
    let status = `Prices updated ${isNaN(upd) ? manifest.updated : upd.toLocaleString()} · latest close ${lastClose} · refreshed automatically once a day after the US market close.`;
    const stale = manifest.tickers.filter((t) => t.stale).map((t) => t.ticker);
    if (stale.length) status += ` ⚠ Today's download failed for ${stale.join(", ")}; using the last saved prices.`;
    if (manifest.failed && manifest.failed.length) status += ` ⚠ No data for ${manifest.failed.join(", ")} (check the symbol in tickers.txt).`;
    $("data-status").textContent = status;
    settings.excluded = settings.excluded.filter((t) => manifest.tickers.some((x) => x.ticker === t));
    renderForm();
    const h = (location.hash || "").slice(1);
    showTab(["day", "freq", "rank", "report", "roivirr", "method", "dl"].includes(h) ? h : "day");
    run();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot); else boot();
})();
