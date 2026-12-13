import { useId, useState } from "react";
import {
  ArrowUpRight,
  Boxes,
  Clock3,
  Layers3,
  ListChecks,
  Server,
  TriangleAlert,
  Workflow,
} from "lucide-react";
import { time, type Metrics, type Series } from "./types";

function curve(values: number[], max: number, width: number, height: number) {
  const step = width / Math.max(1, values.length - 1);
  const y = (v: number) => height - (v / max) * height;
  return values
    .map((v, i) =>
      i === 0
        ? "M0 " + y(v)
        : "C" +
          (i - 0.55) * step +
          " " +
          y(values[i - 1]) +
          " " +
          (i - 0.45) * step +
          " " +
          y(v) +
          " " +
          i * step +
          " " +
          y(v),
    )
    .join(" ");
}
export function Spark({ values }: { values: number[] }) {
  const id = useId();
  const path = curve(values, Math.max(...values, 1), 100, 34);
  return (
    <svg
      className="spark"
      viewBox="0 -2 100 39"
      aria-hidden="true"
      preserveAspectRatio="none"
    >
      <defs>
        <linearGradient x1="0" y1="0" x2="0" y2="1" id={id}>
          <stop stopColor="currentColor" stopOpacity=".19" />
          <stop offset="1" stopColor="currentColor" stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={path + " L100 36 L0 36Z"} fill={"url(#" + id + ")"} />
      <path
        d={path}
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
      />
    </svg>
  );
}
export function Graph({
  series,
  label,
  color = "#704af5",
  unit = "",
  other,
}: {
  series: Series;
  label: string;
  color?: string;
  unit?: string;
  other?: Series;
}) {
  const [minutes, set] = useState(30),
    [focus, select] = useState<number>();
  const id = useId();
  const points = series.points.slice(-minutes),
    second = other?.points.slice(-minutes);
  const vals = points.map((p) => p.value);
  const maxValue = Math.max(1, ...vals, ...(second ?? []).map((v) => v.value));
  const tick =
    maxValue > 40 ? Math.ceil(maxValue / 20) * 5 : Math.ceil(maxValue / 4);
  const max = 4 * tick;
  const line = curve(vals, max, 600, 180);
  const index =
    focus === undefined ? undefined : Math.min(focus, points.length - 1);
  const active = index === undefined ? undefined : points[index];
  const position =
    index === undefined ? 0 : (100 * index) / Math.max(1, vals.length - 1);
  const current = points.at(-1);
  return (
    <section className="card graph">
      <div className="flex justify-between items-start gap-2">
        <div>
          <h2>{label}</h2>
          <div className="legend">
            <i style={{ background: color }} />
            {other ? "Running" : unit || "Images per minute"}
            {other && (
              <>
                <i style={{ background: "#e68a18" }} />
                Desired
              </>
            )}
          </div>
        </div>
        <select
          aria-label={label + " period"}
          className="period"
          value={minutes}
          onChange={(e) => {
            set(Number(e.target.value));
            select(undefined);
          }}
        >
          {[30, 15, 5].map((n) => (
            <option key={n} value={n}>
              Last {n} min
            </option>
          ))}
        </select>
      </div>
      {series.state !== "current" && (
        <p className="notice">
          Data {series.state}
          {current ? " · " + time(current.at) : ""}
        </p>
      )}
      {current ? (
        <div
          className="plot"
          style={{ color }}
          onPointerMove={(e) => {
            const r = e.currentTarget.getBoundingClientRect();
            select(
              Math.max(
                0,
                Math.round(
                  ((e.clientX - r.left) / r.width) * (vals.length - 1),
                ),
              ),
            );
          }}
          onPointerLeave={() => select(undefined)}
          role="slider"
          aria-label={label + " samples"}
          aria-valuemin={0}
          aria-valuemax={vals.length - 1}
          aria-valuenow={index ?? vals.length - 1}
          aria-valuetext={
            time((active ?? current).at) +
            " · " +
            (active ?? current).value +
            " " +
            unit
          }
          tabIndex={0}
          onFocus={() => select(vals.length - 1)}
          onBlur={() => select(undefined)}
          onKeyDown={(e) => {
            if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
              e.preventDefault();
              select(
                Math.max(
                  0,
                  Math.min(
                    vals.length - 1,
                    (index ?? vals.length - 1) +
                      (e.key === "ArrowLeft" ? -1 : 1),
                  ),
                ),
              );
            }
          }}
        >
          {[0, 1, 2, 3, 4].map((n) => (
            <div className="gridline" key={n} style={{ bottom: n * 25 + "%" }}>
              <span>{n * tick}</span>
            </div>
          ))}
          <svg
            width="100%"
            height="100%"
            viewBox="0 0 600 180"
            preserveAspectRatio="none"
            aria-hidden="true"
          >
            <defs>
              <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
                <stop stopColor="currentColor" stopOpacity=".23" />
                <stop offset="1" stopColor="currentColor" stopOpacity=".015" />
              </linearGradient>
            </defs>
            <path d={line + " L600 180 L0 180Z"} fill={"url(#" + id + ")"} />
            <path
              d={line}
              stroke="currentColor"
              fill="none"
              strokeWidth="2.65"
              vectorEffect="non-scaling-stroke"
            />
            {second && (
              <path
                d={curve(
                  second.map((p) => p.value),
                  max,
                  600,
                  180,
                )}
                stroke="#e68a18"
                fill="none"
                strokeDasharray="5 5"
                strokeWidth="2"
                vectorEffect="non-scaling-stroke"
              />
            )}
          </svg>
          {points.map((point, n) =>
            n === 0 ||
            n === vals.length - 1 ||
            (n % Math.ceil(vals.length / 6) === 0 && n < vals.length - 2) ? (
              <span
                className="tick"
                style={{ left: (n * 100) / Math.max(1, vals.length - 1) + "%" }}
                key={n}
              >
                {time(point.at)}
              </span>
            ) : null,
          )}
          {active && (
            <div className="guide" style={{ left: position + "%" }}>
              <i style={{ bottom: (100 * active.value) / max + "%" }} />
              <span style={position > 55 ? { right: 6 } : { left: 6 }}>
                {time(active.at)} · {active.value}
                {second && " / " + second[index!]?.value}
              </span>
            </div>
          )}
        </div>
      ) : (
        <p className="empty">No reported samples.</p>
      )}
    </section>
  );
}

export function Pipeline({ metrics: m }: { metrics: Metrics }) {
  return (
    <section className="card pipeline">
      <div className="flex items-center justify-between">
        <h2>Pipeline status</h2>
        <a href="#monitoring" aria-label="View monitoring">
          <ArrowUpRight size={18} />
        </a>
      </div>
      <ul>
        {[
          {
            icon: Server,
            name: "Active workers",
            value: m.capacity.running,
            tone: "purple",
          },
          {
            icon: Layers3,
            name: "Queue depth",
            value: m.waiting,
            tone: "blue",
          },
          {
            icon: Workflow,
            name: "In flight",
            value: m.inFlight,
            tone: "amber",
          },
          {
            icon: TriangleAlert,
            name: "Dead-letter queue",
            value: m.dlqVisible,
            tone: "red",
          },
        ].map((row) => (
          <li key={row.name}>
            <span className={"picture " + row.tone}>
              <row.icon />
            </span>
            {row.name}
            <b>{row.value}</b>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function Monitoring({ metrics: m }: { metrics: Metrics }) {
  const s = m.series;
  return (
    <>
      <div className="notice">
        {import.meta.env.MODE === "live" ? "AWS metrics" : "Simulated metrics"}{" "}
        · Sample window ending {time(m.observedAt)} local time.
        {import.meta.env.MODE !== "live" && " No AWS connection."}
      </div>
      <div className="pair">
        <Graph series={s.visible} label="Queue depth" unit="Visible messages" />
        <Pipeline metrics={m} />
      </div>
      <div className="twocol">
        <Graph
          series={s.runningTasks}
          other={s.desiredTasks}
          label="Worker capacity"
        />
        <Graph
          series={s.imagesPerMinute}
          label="Processing activity"
          color="#09876c"
        />
        <Graph series={s.cpuPercent} label="CPU utilization" unit="Percent" />
        <Graph
          series={s.memoryPercent}
          label="Memory utilization"
          unit="Percent"
          color="#1681ca"
        />
        <Graph series={s.oldestSeconds} label="Oldest message" unit="Seconds" />
        <Graph
          series={s.processingP95Ms}
          label="P95 processing time"
          unit="Milliseconds"
          color="#09876c"
        />
        <Graph
          series={s.failedAttempts}
          label="Failed attempts"
          unit="Attempts per minute"
          color="#d34863"
        />
        <section className="card pad">
          <h2>Scaling activity</h2>
          <p className="muted">Changes in sampled running workers</p>
          {s.runningTasks.points.map((p, i, points) =>
            i && points[i - 1].value !== p.value ? (
              <div className="scale-row" key={p.at}>
                <Boxes size={16} /> {points[i - 1].value} → {p.value} workers{" "}
                <Clock3 className="ml-auto" size={14} />
                {time(p.at)}
              </div>
            ) : null,
          )}
          <div className="scale-row">
            <ListChecks size={16} /> Current target{" "}
            <b className="ml-auto">{m.capacity.desired}</b>
          </div>
        </section>
      </div>
    </>
  );
}
