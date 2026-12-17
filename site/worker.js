/* Runs the backtest off the main thread so the page stays responsive. */
importScripts("engine.js");
const cache = {};

async function load(t) {
  if (!cache[t]) {
    const r = await fetch("data/" + encodeURIComponent(t) + ".json", { cache: "no-cache" });
    if (!r.ok) throw new Error("Could not load prices for " + t);
    cache[t] = DCA.prepare(await r.json());
  }
  return cache[t];
}

self.onmessage = async (e) => {
  const m = e.data;
  try {
    const series = await Promise.all(m.tickers.map(load));
    if (m.cmd === "run") {
      const trailing = DCA.trailing(series, m.spec, m.windows, null);
      let rolling = null;
      if (m.rolling.years.length) {
        rolling = DCA.rolling(series, m.spec, m.rolling.years, m.rolling.step, null,
          (p, msg) => self.postMessage({ id: m.id, type: "progress", p, msg }));
      }
      self.postMessage({ id: m.id, type: "done", trailing, rolling });
    } else if (m.cmd === "report") {
      const r = DCA.report(series, m.spec, m.schedule, DCA.dayNum(m.from), DCA.dayNum(m.to));
      const c = r.combined, n = c.days.length, step = Math.max(1, Math.ceil(n / 700));
      const days = [], value = [], invested = [];
      for (let i = 0; i < n; i += step) { days.push(c.days[i]); value.push(c.value[i]); invested.push(c.invested[i]); }
      if (n && days[days.length - 1] !== c.days[n - 1]) { days.push(c.days[n - 1]); value.push(c.value[n - 1]); invested.push(c.invested[n - 1]); }
      self.postMessage({ id: m.id, type: "report", rows: r.rows, annual: r.annual, combined: { days, value, invested } });
    }
  } catch (err) {
    self.postMessage({ id: m.id, type: "error", msg: String((err && err.message) || err) });
  }
};
