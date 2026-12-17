// Runs the browser engine in Node on site/data-style JSON files and prints results as JSON.
// usage: node tests/js_run.cjs <data_dir> <spec.json>
const fs = require("fs"), path = require("path");
const DCA = require(path.join(__dirname, "..", "site", "engine.js"));
const [dir, specPath] = process.argv.slice(2);
const job = JSON.parse(fs.readFileSync(specPath, "utf8"));
const series = job.tickers.map((t) => DCA.prepare(JSON.parse(fs.readFileSync(path.join(dir, t + ".json"), "utf8"))));
const t0 = Date.now();
const out = {};
if (job.trailing) out.trailing = DCA.trailing(series, job.spec, job.trailing, null);
const t1 = Date.now();
if (job.rolling) out.rolling = DCA.rolling(series, job.spec, job.rolling.years, job.rolling.step, null);
const t2 = Date.now();
if (job.report) {
  const r = DCA.report(series, job.spec, job.report.schedule, DCA.dayNum(job.report.from), DCA.dayNum(job.report.to));
  out.report = { rows: r.rows, annual: r.annual };
}
out.ms = { trailing: t1 - t0, rolling: t2 - t1 };
process.stdout.write(JSON.stringify(out));
