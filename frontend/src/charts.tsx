import { Fragment, useId, useState } from "react";
import {
  Activity,
  ArrowDownRight,
  ArrowRight,
  ArrowUpRight,
  Clock3,
  Cpu,
  Database,
  HardDrive,
  Image as ImageIcon,
  Layers3,
  ListChecks,
  RefreshCw,
  Server,
  TriangleAlert,
  Workflow,
} from "lucide-react";
import {
  active,
  failed,
  short,
  size,
  stamp,
  time,
  type ImageJob,
  type LiveSample,
  type Metrics,
  type Series,
  type WorkspaceSummary,
} from "./types";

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
  color = "#8b5cf6",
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
                <i style={{ background: "#fbbf24" }} />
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
                stroke="#fbbf24"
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

function latestValue(series: Series): number | undefined {
  return series.points.at(-1)?.value;
}

function exactTime(at?: string) {
  return at
    ? new Date(at).toLocaleTimeString("en-GB", {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      })
    : "—";
}

function scalingKind(cause: string, description: string) {
  const text = (description + " " + cause).toLowerCase();
  if (
    text.includes("idle") ||
    text.includes("scale in") ||
    text.includes("scale-in") ||
    text.includes("below")
  ) {
    return "in";
  }
  return "out";
}

function PipelineFlow({
  metrics: m,
  admitted,
  uploaded,
  processing,
  completed,
  failedCount,
  cpu,
  memory,
  oldest,
}: {
  metrics: Metrics;
  admitted: boolean;
  uploaded: number;
  processing: number;
  completed: number;
  failedCount: number;
  cpu?: number;
  memory?: number;
  oldest?: number;
}) {
  const queueBusy = m.waiting > 0 || m.inFlight > 0 || processing > 0;
  const ecsBusy =
    m.capacity.running > 0 &&
    (queueBusy || m.capacity.pending > 0 || m.capacity.desired > 1);
  const scalingOut = m.capacity.pending > 0 || m.capacity.desired > m.capacity.running;
  const bounds =
    m.capacity.min !== undefined && m.capacity.max !== undefined
      ? `${m.capacity.min}–${m.capacity.max}`
      : "1–5";
  const stages = [
    {
      id: "s3-in",
      name: "S3 Originals",
      icon: HardDrive,
      tone: admitted ? "sky" : "amber",
      active: queueBusy || uploaded > 0,
      primary: `${uploaded} uploaded`,
      detail: admitted ? "Event trigger active" : "Uploads paused",
    },
    {
      id: "sqs",
      name: "SQS Queue",
      icon: Layers3,
      tone: m.dlqVisible > 0 ? "rose" : m.waiting > 0 ? "amber" : "sky",
      active: queueBusy,
      primary: `${m.waiting} visible · ${m.inFlight} in flight`,
      detail: `DLQ ${m.dlqVisible} · Oldest ${oldest !== undefined ? Math.round(oldest) + "s" : "—"}`,
    },
    {
      id: "ecs",
      name: "ECS Fargate",
      icon: Server,
      tone: scalingOut ? "amber" : m.capacity.running > 0 ? "emerald" : "rose",
      active: ecsBusy || scalingOut,
      primary: `${m.capacity.running} / ${m.capacity.desired} tasks`,
      detail: `${m.capacity.pending ? `${m.capacity.pending} pending · ` : ""}Bounds ${bounds} · CPU ${cpu !== undefined ? cpu.toFixed(1) + "%" : "—"} · Mem ${memory !== undefined ? memory.toFixed(1) + "%" : "—"}`,
    },
    {
      id: "s3-out",
      name: "S3 Thumbnails",
      icon: ImageIcon,
      tone: "emerald",
      active: m.inFlight > 0 || completed > 0,
      primary: `${completed} thumbnails`,
      detail: "300px JPEG output",
    },
    {
      id: "ddb",
      name: "DynamoDB",
      icon: Database,
      tone: failedCount > 0 ? "amber" : "violet",
      active: processing > 0 || completed > 0,
      primary: `${processing} active · ${completed} done`,
      detail: `${failedCount} failed records`,
    },
  ];

  return (
    <section
      className="card pad flow-card"
      aria-label="Live AWS pipeline architecture"
    >
      <div className="flex items-center justify-between gap-2 flex-wrap mb-3">
        <div>
          <h2>Pipeline flow</h2>
          <p className="muted">
            End-to-end event pipeline from encrypted upload to DynamoDB status
          </p>
        </div>
        <span className={"dash-pill " + (queueBusy ? "live" : "idle")}>
          <i aria-hidden="true" />
          {scalingOut
            ? "Scaling ECS tasks"
            : queueBusy
              ? "Processing queue active"
              : "Workers idle · ready"}
        </span>
      </div>
      <div className="flow-strip">
        {stages.map((stage, idx) => (
          <div className="flow-step" key={stage.id}>
            <div
              className={
                "flow-node " +
                stage.tone +
                (stage.active ? " is-active" : "")
              }
            >
              <div className="flow-node-head">
                <span className="flow-icon">
                  <stage.icon size={17} />
                </span>
                <strong>{stage.name}</strong>
              </div>
              <div className="flow-metric">{stage.primary}</div>
              <div className="flow-sub">{stage.detail}</div>
            </div>
            {idx < stages.length - 1 && (
              <div
                className={"flow-link" + (queueBusy ? " pulsing" : "")}
                aria-hidden="true"
              >
                <span className="flow-track" />
                <ArrowRight size={15} />
              </div>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}

export function TelemetryStatusBar({
  isLive,
  lastUpdated,
  staleSeconds,
  pollSeconds,
  onPollChange,
  onRefreshNow,
  refreshing,
  apiError,
  cwStale,
}: {
  isLive: boolean;
  lastUpdated?: string;
  staleSeconds?: number;
  pollSeconds: number;
  onPollChange?: (seconds: number) => void;
  onRefreshNow?: () => void;
  refreshing?: boolean;
  apiError?: string;
  cwStale?: boolean;
}) {
  const disconnected = Boolean(apiError) || (staleSeconds !== undefined && staleSeconds >= 12);
  const pillClass = apiError ? "err" : disconnected ? "amber" : "live";
  const label = apiError
    ? "API error · stale snapshot"
    : disconnected
      ? `STALE · ${staleSeconds}s ago`
      : isLive
        ? "LIVE"
        : "Simulated metrics · Local demo";

  return (
    <>
      <div className="dash-bar card">
        <div className="dash-meta">
          <span className={"dash-pill " + pillClass} data-testid="telemetry-status">
            <i aria-hidden="true" />
            <Activity size={14} />
            {label}
          </span>
          <span className="dash-stamp">
            <Clock3 size={14} />
            Last updated: <strong>{exactTime(lastUpdated)}</strong>
            {cwStale ? " · CloudWatch historical lag" : ""}
          </span>
        </div>
        <div className="dash-actions">
          {onPollChange && (
            <label className="dash-poll-label">
              <span>Refresh</span>
              <select
                aria-label="Auto-refresh interval"
                className="period"
                value={pollSeconds}
                onChange={(e) => onPollChange(Number(e.target.value))}
              >
                <option value={4}>Every 4s</option>
                <option value={5}>Every 5s</option>
                <option value={10}>Every 10s</option>
                <option value={0}>Paused</option>
              </select>
            </label>
          )}
          {onRefreshNow && (
            <button
              type="button"
              className="secondary dash-refresh-btn"
              onClick={onRefreshNow}
              disabled={refreshing}
            >
              <RefreshCw
                size={14}
                className={refreshing ? "animate-spin" : ""}
              />
              Refresh now
            </button>
          )}
        </div>
      </div>
      {apiError && (
        <p className="notice red" role="alert">
          {apiError}
          {lastUpdated
            ? ` Last valid snapshot was at ${exactTime(lastUpdated)} (marked stale).`
            : ""}
        </p>
      )}
    </>
  );
}

export function LivePipelineFour({
  metrics: m,
  batchId = "",
  selectedCount = 0,
  batchUploaded,
  uploadingCount = 0,
  acceptedCount = 0,
  batchQueued = 0,
  batchTotal,
  transferPercent,
  transferBusy,
  completed,
  failedCount,
  processing,
  remaining = 0,
  workspace,
  admitted,
  stale,
}: {
  metrics?: Metrics;
  batchId?: string;
  selectedCount?: number;
  batchUploaded: number;
  uploadingCount?: number;
  acceptedCount?: number;
  batchQueued?: number;
  batchTotal: number;
  transferPercent: number;
  transferBusy: boolean;
  completed: number;
  failedCount: number;
  processing: number;
  remaining?: number;
  workspace?: WorkspaceSummary;
  admitted: boolean;
  stale: boolean;
}) {
  const waiting = m?.waiting ?? 0;
  const inFlight = m?.inFlight ?? 0;
  const dlq = m?.dlqVisible ?? 0;
  const running = m?.capacity.running ?? 0;
  const desired = m?.capacity.desired ?? 0;
  const pending = m?.capacity.pending ?? 0;
  const bounds =
    m?.capacity.min !== undefined && m?.capacity.max !== undefined
      ? `${m.capacity.min}–${m.capacity.max}`
      : "—";
  const latestScale = m?.scalingEvents[0];
  const scalingStatus = !m
    ? "Awaiting AWS status"
    : pending > 0 || desired > running
      ? `Scaling ${running} → ${desired} workers`
      : running > 1
        ? `Scaled active (${running} workers)`
        : latestScale
          ? latestScale.description
          : "Steady at baseline";
  const selectedTotal = Math.max(selectedCount, batchTotal);
  const resultsDenominator = Math.max(selectedCount, acceptedCount, batchTotal);

  const cards = [
    {
      id: "upload",
      title: "1. Upload",
      subtitle: "Browser → S3 presigned upload",
      icon: HardDrive,
      active: transferBusy || batchUploaded > 0 || uploadingCount > 0,
      glow: transferBusy
        ? "glow-purple"
        : batchUploaded > 0
          ? "glow-blue"
          : "",
      primary: `${batchUploaded.toLocaleString()}${selectedTotal > 0 ? ` / ${selectedTotal.toLocaleString()}` : ""}`,
      unit: "Uploaded to S3 / Selected",
      rows: [
        [
          "Uploads in progress",
          uploadingCount > 0
            ? `${uploadingCount.toLocaleString()} (${transferPercent}%)`
            : batchTotal > 0
              ? `${transferPercent}% sent`
              : "Ready",
        ],
        ["Accepted in pipeline", acceptedCount.toLocaleString()],
        ["Upload admission", admitted ? "Open" : "Paused"],
      ],
    },
    {
      id: "sqs",
      title: "2. SQS Queue",
      subtitle: "Decoupled job buffering",
      icon: Layers3,
      active: waiting > 0 || inFlight > 0 || batchQueued > 0,
      glow: !m
        ? ""
        : waiting > 0 || inFlight > 0 || batchQueued > 0
          ? "glow-blue"
          : "",
      primary: m ? waiting.toLocaleString() : "—",
      unit: "Messages waiting (SQS)",
      rows: [
        ["Messages in flight", m ? inFlight.toLocaleString() : "—"],
        ["Batch queued pickup", batchQueued.toLocaleString()],
        ["DLQ count", m ? dlq.toLocaleString() : "—"],
      ],
    },
    {
      id: "ecs",
      title: "3. ECS Fargate Workers",
      subtitle: "Queue-scaled container workers",
      icon: Server,
      active: pending > 0 || desired > 1 || running > 1 || inFlight > 0,
      glow:
        pending > 0 || desired > running || running > 1 || inFlight > 0
          ? "glow-purple"
          : "",
      primary: m ? `${running} / ${desired}` : "—",
      unit: "Running / desired tasks",
      rows: [
        ["Pending tasks", m ? String(pending) : "—"],
        ["Min / max capacity", bounds],
        ["Autoscaling", scalingStatus],
      ],
    },
    {
      id: "results",
      title: "4. Results",
      subtitle: "Current batch thumbnails & state",
      icon: ImageIcon,
      active: completed > 0 || processing > 0,
      glow:
        completed > 0 && remaining === 0 && processing === 0
          ? "glow-blue"
          : processing > 0 || remaining > 0
            ? "glow-purple"
            : "",
      primary: `${completed.toLocaleString()}${resultsDenominator > 0 ? ` / ${resultsDenominator.toLocaleString()}` : ""}`,
      unit: "Successfully processed (batch)",
      rows: [
        ["Processing", processing.toLocaleString()],
        ["Failed images", failedCount.toLocaleString()],
        ["Remaining", remaining.toLocaleString()],
      ],
    },
  ];

  const flowLive =
    transferBusy || waiting > 0 || inFlight > 0 || processing > 0 || pending > 0;

  return (
    <section
      className="pipeline-four-wrap"
      aria-label="Live 4-stage processing pipeline"
    >
      <div className="pipeline-four">
        {cards.map((card, i) => (
          <Fragment key={card.id}>
            <article
              className={
                "card p4-card " +
                card.glow +
                (card.active ? " is-active" : "") +
                (stale ? " is-stale" : "")
              }
            >
              <div className="p4-head">
                <span className="flow-icon">
                  <card.icon size={17} />
                </span>
                <div className="min-w-0">
                  <h3>{card.title}</h3>
                  <small>{card.subtitle}</small>
                </div>
              </div>
              <div className="p4-stat">
                <strong>{card.primary}</strong>
                <span>{card.unit}</span>
              </div>
              <dl className="p4-facts">
                {card.rows.map(([k, v]) => (
                  <div key={k}>
                    <dt>{k}</dt>
                    <dd>{v}</dd>
                  </div>
                ))}
              </dl>
            </article>
            {i < cards.length - 1 && (
              <div
                className={
                  "dotted-connector" + (flowLive ? " is-active" : "")
                }
                aria-hidden="true"
              >
                <span className="dotted-line" />
                <ArrowRight size={15} />
              </div>
            )}
          </Fragment>
        ))}
      </div>

      <div className="batch-scope-grid">
        <div
          className="card pad scope-panel"
          aria-label="Current batch metrics"
        >
          <div className="scope-head">
            <div>
              <h3>Current batch</h3>
              <p className="muted">
                {batchId
                  ? `Batch ${short(batchId)} · Reconciled with DynamoDB & SQS`
                  : "Select images to start a tracked batch"}
              </p>
            </div>
            <span className="scope-badge active">Current Batch Only</span>
          </div>
          <div className="scope-metrics-grid">
            <div className="scope-cell">
              <span>Selected</span>
              <strong>{selectedCount.toLocaleString()}</strong>
            </div>
            <div className="scope-cell">
              <span>Uploaded to S3</span>
              <strong>{batchUploaded.toLocaleString()}</strong>
            </div>
            <div className="scope-cell">
              <span>Uploading</span>
              <strong>{uploadingCount.toLocaleString()}</strong>
            </div>
            <div className="scope-cell">
              <span>Accepted</span>
              <strong>{acceptedCount.toLocaleString()}</strong>
            </div>
            <div className="scope-cell">
              <span>Batch queued</span>
              <strong>{batchQueued.toLocaleString()}</strong>
            </div>
            <div className="scope-cell">
              <span>Waiting in SQS</span>
              <strong>{m ? waiting.toLocaleString() : "—"}</strong>
            </div>
            <div className="scope-cell">
              <span>In flight (SQS)</span>
              <strong>{m ? inFlight.toLocaleString() : "—"}</strong>
            </div>
            <div className="scope-cell">
              <span>Processing</span>
              <strong>{processing.toLocaleString()}</strong>
            </div>
            <div className="scope-cell tone-green">
              <span>Completed</span>
              <strong>{completed.toLocaleString()}</strong>
            </div>
            <div className="scope-cell tone-red">
              <span>Failed</span>
              <strong>{failedCount.toLocaleString()}</strong>
            </div>
            <div className="scope-cell">
              <span>Remaining</span>
              <strong>{remaining.toLocaleString()}</strong>
            </div>
          </div>
        </div>

        {workspace && (
          <div
            className="card pad scope-panel"
            aria-label="Overall workspace totals"
          >
            <div className="scope-head">
              <div>
                <h3>Overall workspace</h3>
                <p className="muted">
                  Historical totals across all workspace batches
                </p>
              </div>
              <span className="scope-badge muted">Lifetime Totals</span>
            </div>
            <div className="scope-metrics-grid workspace-four">
              <div className="scope-cell">
                <span>Total uploaded</span>
                <strong>{workspace.uploaded.toLocaleString()}</strong>
              </div>
              <div className="scope-cell">
                <span>Currently processing</span>
                <strong>{workspace.processing.toLocaleString()}</strong>
              </div>
              <div className="scope-cell tone-green">
                <span>Successfully processed</span>
                <strong>{workspace.completed.toLocaleString()}</strong>
              </div>
              <div className="scope-cell tone-red">
                <span>Total failed</span>
                <strong>{workspace.failed.toLocaleString()}</strong>
              </div>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}

export function ScalingEventsCard({
  metrics: m,
}: {
  metrics: Metrics;
}) {
  const boundsLabel =
    m.capacity.min !== undefined && m.capacity.max !== undefined
      ? `${m.capacity.min}–${m.capacity.max}`
      : "—";
  return (
    <section className="card pad scaling-card">
      <div className="flex items-center justify-between gap-2">
        <div>
          <h2>Application Auto Scaling events</h2>
          <p className="muted">
            Actual AWS ECS step-scaling decisions &amp; timestamps
          </p>
        </div>
        <span className="dash-bounds">Bounds {boundsLabel}</span>
      </div>
      <div className="scale-policy-note" aria-label="Autoscaling policy details">
        <div>
          <strong>Scale-out rule:</strong> SQS visible &ge; 20 (1/1 &times; 60s Maximum) &rarr; +1 (20&ndash;99), +2 (100&ndash;299), +4 (&ge;300) · 30s cooldown
        </div>
        <div>
          <strong>Scale-in rule:</strong> SQS visible = 0 for 3 &times; 60s &rarr; &minus;1 task · CloudWatch SQS lag ~60&ndash;120s + ~30s Fargate pull
        </div>
      </div>
      {m.scalingEvents.length > 0 ? (
        <div className="scale-list">
          {m.scalingEvents.map((ev) => {
            const dir = scalingKind(ev.cause, ev.description);
            return (
              <div className="scale-row" key={ev.id}>
                <span className={"scale-badge " + dir}>
                  {dir === "in" ? (
                    <ArrowDownRight size={14} />
                  ) : (
                    <ArrowUpRight size={14} />
                  )}
                  {dir === "in" ? "Scale in" : "Scale out"}
                </span>
                <div className="scale-info">
                  <strong>{ev.description}</strong>
                  <small>{ev.cause || ev.statusCode}</small>
                </div>
                <div className="scale-time">
                  <span>{stamp(ev.startedAt)}</span>
                  <small>{ev.statusCode}</small>
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <p className="muted my-4">
          No recent AWS Application Auto Scaling activities recorded for this
          service.
        </p>
      )}
      <div className="scale-row">
        <ListChecks size={16} /> Current ECS target / running{" "}
        <b className="ml-auto">
          {m.capacity.desired} desired · {m.capacity.running} running ·{" "}
          {m.capacity.pending} pending
        </b>
      </div>
    </section>
  );
}

export function LiveDualGraph({
  liveHistory,
  visibleSeries,
  runningSeries,
}: {
  liveHistory: LiveSample[];
  visibleSeries: Series;
  runningSeries: Series;
}) {
  const [source, setSource] = useState<"live" | "cw">("live");
  const [focus, select] = useState<number>();
  const gradId = useId();

  const cwLen = Math.min(
    visibleSeries.points.length,
    runningSeries.points.length,
  );
  const useLive = source === "live" && liveHistory.length > 0;
  const points = useLive
    ? liveHistory.map((p) => ({
        at: p.at,
        queue: p.waiting,
        workers: p.running,
        desired: p.desired,
      }))
    : visibleSeries.points.slice(-cwLen).map((p, i) => ({
        at: p.at,
        queue: p.value,
        workers: runningSeries.points.slice(-cwLen)[i]?.value ?? 0,
        desired: runningSeries.points.slice(-cwLen)[i]?.value ?? 0,
      }));

  const queueVals = points.map((p) => p.queue);
  const workerVals = points.map((p) => p.workers);
  const maxQueueRaw = Math.max(10, ...queueVals);
  const qStep = Math.ceil(maxQueueRaw / 4 / 5) * 5 || Math.ceil(maxQueueRaw / 4);
  const maxQueue = Math.max(4, 4 * qStep);
  const maxWorkers = Math.max(5, ...workerVals, ...points.map((p) => p.desired));

  const qLine = curve(queueVals, maxQueue, 600, 180);
  const wLine = curve(workerVals, maxWorkers, 600, 180);
  const index =
    focus === undefined ? undefined : Math.min(focus, points.length - 1);
  const activePoint = index === undefined ? undefined : points[index];
  const current = points.at(-1);
  const pos =
    index === undefined ? 0 : (100 * index) / Math.max(1, points.length - 1);

  return (
    <section className="card graph dual-graph">
      <div className="flex justify-between items-start gap-2 flex-wrap">
        <div>
          <h2>Queue depth &amp; running workers over time</h2>
          <div className="legend">
            <i style={{ background: "#38bdf8" }} />
            SQS visible messages (left)
            <i style={{ background: "#34d399" }} />
            Running ECS tasks (right)
          </div>
        </div>
        <select
          aria-label="Queue and worker timeline source"
          className="period"
          value={source}
          onChange={(e) => {
            setSource(e.target.value as "live" | "cw");
            select(undefined);
          }}
        >
          <option value="live">Live AWS stream (5s polls)</option>
          <option value="cw">CloudWatch window (1m steps)</option>
        </select>
      </div>
      {useLive && points.length < 2 && (
        <p className="notice">
          Collecting live 5s samples ({points.length} captured) · keep this tab
          open during upload to watch queue growth and ECS scale-out live.
        </p>
      )}
      {!useLive && visibleSeries.state !== "current" && (
        <p className="notice">
          CloudWatch {visibleSeries.state} · switch to Live AWS stream for
          immediate SQS/ECS readings.
        </p>
      )}
      {current ? (
        <div
          className="plot dual-plot"
          style={{ color: "#38bdf8" }}
          onPointerMove={(e) => {
            const r = e.currentTarget.getBoundingClientRect();
            select(
              Math.max(
                0,
                Math.round(
                  ((e.clientX - r.left) / r.width) * Math.max(0, points.length - 1),
                ),
              ),
            );
          }}
          onPointerLeave={() => select(undefined)}
          role="slider"
          aria-label="Live queue and worker samples"
          aria-valuemin={0}
          aria-valuemax={Math.max(0, points.length - 1)}
          aria-valuenow={index ?? Math.max(0, points.length - 1)}
          aria-valuetext={`${exactTime((activePoint ?? current).at)} · ${(activePoint ?? current).queue} queued · ${(activePoint ?? current).workers} running workers`}
          tabIndex={0}
          onFocus={() => select(Math.max(0, points.length - 1))}
          onBlur={() => select(undefined)}
          onKeyDown={(e) => {
            if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
              e.preventDefault();
              select(
                Math.max(
                  0,
                  Math.min(
                    points.length - 1,
                    (index ?? points.length - 1) +
                      (e.key === "ArrowLeft" ? -1 : 1),
                  ),
                ),
              );
            }
          }}
        >
          {[0, 1, 2, 3, 4].map((n) => (
            <div className="gridline" key={n} style={{ bottom: n * 25 + "%" }}>
              <span>{n * qStep}</span>
              <span className="right-axis">
                {Math.round((n * maxWorkers) / 4)}
              </span>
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
              <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
                <stop stopColor="#38bdf8" stopOpacity=".28" />
                <stop offset="1" stopColor="#38bdf8" stopOpacity=".02" />
              </linearGradient>
            </defs>
            <path d={qLine + " L600 180 L0 180Z"} fill={`url(#${gradId})`} />
            <path
              d={qLine}
              stroke="#38bdf8"
              fill="none"
              strokeWidth="2.5"
              vectorEffect="non-scaling-stroke"
            />
            <path
              d={wLine}
              stroke="#34d399"
              fill="none"
              strokeWidth="2.5"
              vectorEffect="non-scaling-stroke"
            />
            {points.length === 1 && (
              <>
                <circle
                  cx={300}
                  cy={180 - (points[0].queue / maxQueue) * 180}
                  r={5}
                  fill="#38bdf8"
                />
                <circle
                  cx={300}
                  cy={180 - (points[0].workers / maxWorkers) * 180}
                  r={5}
                  fill="#34d399"
                />
              </>
            )}
          </svg>
          {points.map((point, n) =>
            n === 0 ||
            n === points.length - 1 ||
            (points.length > 5 &&
              n % Math.ceil(points.length / 5) === 0 &&
              n < points.length - 1) ? (
              <span
                className="tick"
                style={{
                  left: (n * 100) / Math.max(1, points.length - 1) + "%",
                }}
                key={n + point.at}
              >
                {exactTime(point.at)}
              </span>
            ) : null,
          )}
          {activePoint && (
            <div className="guide" style={{ left: pos + "%" }}>
              <i
                style={{
                  bottom: (100 * activePoint.queue) / maxQueue + "%",
                }}
              />
              <span style={pos > 55 ? { right: 6 } : { left: 6 }}>
                {exactTime(activePoint.at)} · {activePoint.queue} msg ·{" "}
                {activePoint.workers}/{activePoint.desired} workers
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

export function Monitoring({
  metrics: m,
  jobs = [],
  workspace,
  liveHistory = [],
  admitted = true,
  lastUpdated,
  staleSeconds,
  pollSeconds = 4,
  onPollChange,
  onRefreshNow,
  refreshing = false,
  apiError = "",
  isLive = import.meta.env.MODE === "live",
}: {
  metrics: Metrics;
  jobs?: ImageJob[];
  workspace?: WorkspaceSummary;
  liveHistory?: LiveSample[];
  admitted?: boolean;
  lastUpdated?: string;
  staleSeconds?: number;
  pollSeconds?: number;
  onPollChange?: (seconds: number) => void;
  onRefreshNow?: () => void;
  refreshing?: boolean;
  apiError?: string;
  isLive?: boolean;
}) {
  const s = m.series;
  const cpu = latestValue(s.cpuPercent);
  const memory = latestValue(s.memoryPercent);
  const oldest = latestValue(s.oldestSeconds);
  const processing = workspace ? workspace.processing : jobs.filter(active).length;
  const completed = workspace
    ? workspace.completed
    : jobs.filter((j) => j.status === "COMPLETED").length;
  const failedCount = workspace ? workspace.failed : jobs.filter(failed).length;
  const uploaded = workspace ? workspace.uploaded : jobs.length;
  const cwStale = [
    s.cpuPercent.state,
    s.memoryPercent.state,
    s.visible.state,
  ].some((state) => state === "stale" || state === "partial");
  const boundsLabel =
    m.capacity.min !== undefined && m.capacity.max !== undefined
      ? `${m.capacity.min}–${m.capacity.max}`
      : "—";

  return (
    <div className="infra-dash">
      <TelemetryStatusBar
        isLive={isLive}
        lastUpdated={lastUpdated ?? m.observedAt}
        staleSeconds={staleSeconds}
        pollSeconds={pollSeconds}
        onPollChange={onPollChange}
        onRefreshNow={onRefreshNow}
        refreshing={refreshing}
        apiError={apiError}
        cwStale={cwStale}
      />

      <div className="kpi-grid">
        <section className="card kpi-card">
          <div className="kpi-head">
            <span>SQS Queue Depth</span>
            <Layers3 size={16} />
          </div>
          <strong>{m.waiting}</strong>
          <small>
            {m.inFlight} in flight · Oldest{" "}
            {oldest !== undefined ? `${Math.round(oldest)}s` : "—"}
          </small>
        </section>
        <section className="card kpi-card">
          <div className="kpi-head">
            <span>ECS Fargate Workers</span>
            <Server size={16} />
          </div>
          <strong>
            {m.capacity.running} / {m.capacity.desired}
          </strong>
          <small>
            {m.capacity.pending} pending · Min–Max {boundsLabel}
          </small>
        </section>
        <section className="card kpi-card">
          <div className="kpi-head">
            <span>Dead-Letter Queue</span>
            <TriangleAlert size={16} />
          </div>
          <strong>{m.dlqVisible}</strong>
          <small>
            {m.dlqVisible > 0
              ? "Retained failed messages"
              : "No messages in DLQ"}
          </small>
        </section>
        <section className="card kpi-card">
          <div className="kpi-head">
            <span>CloudWatch CPU &amp; Mem</span>
            <Cpu size={16} />
          </div>
          <strong>
            {cpu !== undefined ? `${cpu.toFixed(1)}%` : "—"} ·{" "}
            {memory !== undefined ? `${memory.toFixed(1)}%` : "—"}
          </strong>
          <small>
            Window state: {s.cpuPercent.state} / {s.memoryPercent.state}
          </small>
        </section>
        <section className="card kpi-card">
          <div className="kpi-head">
            <span>Workspace Images</span>
            <ImageIcon size={16} />
          </div>
          <strong>
            {completed} / {uploaded}
          </strong>
          <small>
            {processing} processing · {failedCount} failed
          </small>
        </section>
      </div>

      <PipelineFlow
        metrics={m}
        admitted={admitted}
        uploaded={uploaded}
        processing={processing}
        completed={completed}
        failedCount={failedCount}
        cpu={cpu}
        memory={memory}
        oldest={oldest}
      />

      <div className="pair">
        <LiveDualGraph
          liveHistory={liveHistory}
          visibleSeries={s.visible}
          runningSeries={s.runningTasks}
        />
        <Pipeline metrics={m} />
      </div>

      <div className="twocol">
        <ScalingEventsCard metrics={m} />

        <Graph
          series={s.visible}
          label="Queue depth"
          unit="Visible messages"
          color="#38bdf8"
        />
        <Graph
          series={s.runningTasks}
          other={s.desiredTasks}
          label="Worker capacity"
          color="#34d399"
        />
        <Graph
          series={s.imagesPerMinute}
          label="Processing activity"
          color="#10b981"
        />
        <Graph
          series={s.cpuPercent}
          label="CPU utilization"
          unit="Percent"
          color="#a78bfa"
        />
        <Graph
          series={s.memoryPercent}
          label="Memory utilization"
          unit="Percent"
          color="#38bdf8"
        />
        <Graph
          series={s.oldestSeconds}
          label="Oldest message"
          unit="Seconds"
          color="#fbbf24"
        />
        <Graph
          series={s.processingP95Ms}
          label="P95 processing time"
          unit="Milliseconds"
          color="#34d399"
        />
        <Graph
          series={s.failedAttempts}
          label="Failed attempts"
          unit="Attempts per minute"
          color="#fb7185"
        />
      </div>

      {(m.reliability || (m.alarms && m.alarms.length > 0)) && (
        <div className="pair">
          {m.reliability && (
            <section className="card pad">
              <h2>Reliability &amp; compression savings</h2>
              <p className="muted mt-1">
                30-minute CloudWatch worker log metric filters and payload efficiency
              </p>
              <div className="scope-metrics-grid mt-4">
                <div className="scope-cell">
                  <span>Retries</span>
                  <strong>{m.reliability.retries.toLocaleString()}</strong>
                </div>
                <div className="scope-cell">
                  <span>Duplicates skipped</span>
                  <strong>{m.reliability.duplicateEvents.toLocaleString()}</strong>
                </div>
                <div className="scope-cell">
                  <span>Lease conflicts</span>
                  <strong>{m.reliability.leaseConflicts.toLocaleString()}</strong>
                </div>
                <div className="scope-cell">
                  <span>Leases recovered</span>
                  <strong>{m.reliability.leaseRecoveries.toLocaleString()}</strong>
                </div>
                <div className="scope-cell">
                  <span>Graceful releases</span>
                  <strong>{m.reliability.workerInterruptions.toLocaleString()}</strong>
                </div>
                <div className="scope-cell tone-green">
                  <span>Bytes saved</span>
                  <strong>{size(m.reliability.compressionSavedBytes)}</strong>
                </div>
              </div>
            </section>
          )}
          {m.alarms && m.alarms.length > 0 && (
            <section className="card pad">
              <h2>CloudWatch alarms &amp; incidents</h2>
              <p className="muted mt-1">
                Real-time infrastructure alarm states routed to SNS operations topic
              </p>
              <div className="mt-4">
                {m.alarms.map((alarm) => (
                  <div key={alarm.name} className="alarm-row">
                    <div className="min-w-0">
                      <strong className="block truncate">{alarm.name}</strong>
                      <small className="block truncate">{alarm.reason}</small>
                    </div>
                    <span
                      className={
                        "alarm-pill " +
                        (alarm.state === "ALARM"
                          ? "is-alarm"
                          : alarm.state === "OK"
                            ? "is-ok"
                            : "is-pending")
                      }
                    >
                      {alarm.state}
                    </span>
                  </div>
                ))}
              </div>
            </section>
          )}
        </div>
      )}
    </div>
  );
}
