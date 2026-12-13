import { useState } from "react";
import { BarChart3 } from "lucide-react";
type Run = {
  case: string;
  batch: string;
  mode: string;
  uploads: number;
  uploadFailures: number;
  successful: number;
  failed: number;
  concurrency: number;
  peakQueue: number;
  peakWorkers: number;
  durationSeconds: number;
  imagesPerSecond: number;
  estimatedMarginalUSD: number;
  conversionMs: { mean: number; p95: number };
  endToEndMs: { p95: number };
};
declare const __PHASE_SEVEN__: Run[];
const runs = __PHASE_SEVEN__;
const compare = runs.slice(2, 5);
const names = ["One worker", "Auto · 1–5 workers", "Five ready workers"];
function bars(
  metric: "durationSeconds" | "imagesPerSecond",
  title: string,
  unit: string,
) {
  const max = Math.max(...compare.map((r) => r[metric]));
  return (
    <section className="card pad">
      <h2>{title}</h2>
      {compare.map((r, i) => (
        <div className="bar" key={r.case}>
          <div className="flex justify-between">
            <span>{names[i]}</span>
            <strong>
              {r[metric].toFixed(2)} {unit}
            </strong>
          </div>
          <div>
            <i
              style={{
                width: (r[metric] * 100) / max + "%",
                background: ["#94a3b8", "#7452f7", "#0ca77a"][i],
              }}
            />
          </div>
        </div>
      ))}
    </section>
  );
}
export function Benchmarks() {
  const [run, choose] = useState(runs[3]);
  return (
    <>
      <div className="notice flex items-center gap-2">
        <BarChart3 size={18} />
        Recorded AWS results · Mumbai · 13 December 2026 · Read only
      </div>
      <div className="twocol">
        {bars("durationSeconds", "1,000 images · Elapsed time", "s")}
        {bars("imagesPerSecond", "Throughput", "img/s")}
      </div>
      <p className="muted">
        One trial per mode with identical input bytes and 25 upload threads. In
        LT-04, additional workers first appeared after 182.47 seconds. The
        five-worker run excludes startup time.
      </p>
      <section className="card pad">
        <div className="flex flex-wrap gap-3 justify-between items-center">
          <h2>Experiment details</h2>
          <select
            aria-label="Experiment"
            value={run.case}
            onChange={(e) =>
              choose(runs.find((r) => r.case === e.target.value)!)
            }
          >
            {runs.map((r) => (
              <option key={r.case} value={r.case}>
                {r.case} · {r.uploads.toLocaleString()} images
              </option>
            ))}
          </select>
        </div>
        <p className="mono break-all mt-4">Batch {run.batch}</p>
        <dl className="facts">
          {Object.entries({
            Mode: run.mode,
            "Upload threads": run.concurrency,
            "Total files": run.uploads + run.uploadFailures,
            "Successful uploads": run.uploads,
            "Failed uploads": run.uploadFailures,
            "Completed jobs": run.successful,
            "Failed jobs": run.failed,
            "Elapsed time": run.durationSeconds + " s",
            Throughput: run.imagesPerSecond + " img/s",
            "Mean conversion": run.conversionMs.mean + " ms",
            "P95 conversion": run.conversionMs.p95 + " ms",
            "P95 end to end": (run.endToEndMs.p95 / 1000).toFixed(2) + " s",
            "Peak workers": run.peakWorkers,
            "Peak queue": run.peakQueue,
            "Est. marginal cost": "$" + run.estimatedMarginalUSD,
          }).map(([name, v]) => (
            <div key={name}>
              <dt>{name}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
      </section>
      <p className="muted">
        Marginal estimates exclude idle time and shared monitoring. LT-09
        replayed three existing events and generated no new upload batch.
      </p>
    </>
  );
}
