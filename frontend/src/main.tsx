import "@fontsource-variable/inter";
import "./style.css";
import { useEffect, useState, useCallback, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  ArrowUpFromLine,
  ChartNoAxesCombined,
  ChevronRight,
  CircleAlert,
  CircleCheck,
  CloudUpload,
  Database,
  FlaskConical,
  HardDrive,
  Image as ImageIcon,
  Images,
  LayoutDashboard,
  Menu,
  PanelLeft,
  RefreshCw,
  Settings2,
  TriangleAlert,
  X,
} from "lucide-react";
import { ApiError, collect } from "./client";
import {
  authenticate,
  client,
  ensureSession,
  live,
  onSessionExpired,
  removeLocal,
  resume,
  signIn,
  signOut,
} from "./adapter";
import {
  active,
  emptyWorkspaceSummary,
  failed,
  type Batch,
  type ImageJob,
  type LiveSample,
  type Metrics,
  type WorkspaceSummary,
} from "./types";
import { Graph, Monitoring, Pipeline, Spark } from "./charts";
import { Batches, Detail, Dialog, Gallery, Recent } from "./images";
import { Upload } from "./upload";
import { Benchmarks } from "./bench";
const pages = [
  {
    id: "overview",
    name: "Overview",
    icon: LayoutDashboard,
    sub: live
      ? "Your images and current AWS pipeline activity."
      : "Local image totals and simulated pipeline activity.",
  },
  {
    id: "upload",
    name: "Upload images",
    icon: CloudUpload,
    sub: "Create a batch and follow each image from transfer to thumbnail.",
  },
  {
    id: "gallery",
    name: "Gallery",
    icon: Images,
    sub: "Inspect image metadata and download thumbnails.",
  },
  {
    id: "monitoring",
    name: "Monitoring",
    icon: Activity,
    sub: "Explore worker capacity, queue health and processing times.",
  },
  {
    id: "failures",
    name: "Failed jobs",
    icon: CircleAlert,
    sub: "Inspect failures and see how to prepare a replacement image.",
  },
  {
    id: "benchmarks",
    name: "Benchmarks",
    icon: ChartNoAxesCombined,
    sub: "Compare single-worker, automatic and fixed-capacity runs.",
  },
];
function summarizeJobs(rows: ImageJob[]): WorkspaceSummary {
  let uploaded = 0;
  let awaitingUpload = 0;
  let queued = 0;
  let processing = 0;
  let completed = 0;
  let fail = 0;
  for (const j of rows) {
    if (
      j.uploadedAt ||
      j.status === "PROCESSING" ||
      j.status === "RETRYING" ||
      j.status === "COMPLETED" ||
      j.status === "FAILED"
    ) {
      uploaded++;
      if (j.status === "PENDING") queued++;
    } else if (j.status === "PENDING") {
      awaitingUpload++;
    }
    if (j.status === "COMPLETED") completed++;
    if (failed(j)) fail++;
    if (active(j)) processing++;
  }
  return {
    total: rows.length,
    uploaded,
    awaitingUpload,
    queued,
    processing,
    completed,
    failed: fail,
    remaining: Math.max(0, rows.length - completed - fail),
  };
}

function Overview({
  jobs,
  workspace,
  metrics,
  open,
}: {
  jobs: ImageJob[];
  workspace: WorkspaceSummary;
  metrics?: Metrics;
  open: (j: ImageJob) => void;
}) {
  const finished = workspace.completed || jobs.filter((j) => j.status === "COMPLETED").length,
    errors = workspace.failed || jobs.filter(failed).length,
    totalImages = workspace.total || jobs.length;
  const cards = [
    {
      label: "Total images",
      value: totalImages,
      icon: Images,
      tone: "purple",
      trend: [1, 3, 2, 6, 4, 8, 7, 11, 9, 13, 16],
    },
    {
      label: "Completed",
      value: finished,
      icon: CircleCheck,
      tone: "green",
      trend: [1, 2, 5, 3, 6, 6, 8, 7, 10, 9, 14],
    },
    {
      label: "Success rate",
      value:
        finished + errors
          ? ((100 * finished) / (finished + errors)).toFixed(1) + "%"
          : "—",
      icon: Activity,
      tone: "blue",
      trend: [5, 7, 5, 8, 11, 8, 12, 10, 13, 11, 14],
    },
    {
      label: "Failed",
      value: errors,
      icon: TriangleAlert,
      tone: "red",
      trend: [6, 4, 5, 1, 3, 1, 7, 2, 3, 1, 1],
    },
  ];
  return (
    <>
      <div className="stats">
        {cards.map((c) => (
          <a
            key={c.label}
            href={c.tone === "red" ? "#failures" : "#gallery"}
            className={"card stat " + c.tone}
          >
            <div>
              <span className="picture">
                <c.icon />
              </span>
              {c.label}
            </div>
            <div>
              <strong>{c.value}</strong>
              {!live && <Spark values={c.trend} />}
            </div>
          </a>
        ))}
      </div>
      {metrics ? (
        <div className="pair">
          <Graph
            label="Processing activity"
            series={metrics.series.imagesPerMinute}
          />
          <Pipeline metrics={metrics} />
        </div>
      ) : (
        <p className="notice">
          {live
            ? "Pipeline metrics are unavailable for this session."
            : "Simulated access denied. Pipeline metrics require an operator account."}
        </p>
      )}
      <Recent jobs={jobs} open={open} />
      <Batches jobs={jobs} />
    </>
  );
}
function App() {
  const [loaded, setLoaded] = useState(false);
  const lastMetrics = useRef<{ at: number; data?: Metrics }>({ at: 0 });
  const [hash, route] = useState(location.hash),
    [menu, toggle] = useState(false),
    [fold, collapse] = useState(false);
  const [settings, showSettings] = useState(false),
    [clear, confirm] = useState(false);
  const [feed, setFeed] = useState("current"),
    [paused, pause] = useState(false);
  const [id, choose] = useState(""),
    [jobs, setJobs] = useState<ImageJob[]>([]),
    [failureJobs, setFailureJobs] = useState<ImageJob[]>([]),
    [workspace, setWorkspace] = useState<WorkspaceSummary>(
      emptyWorkspaceSummary(),
    ),
    [metrics, setMetrics] = useState<Metrics>(),
    [liveHistory, setLiveHistory] = useState<LiveSample[]>([]),
    [metricsError, setMetricsError] = useState(""),
    [metricsUpdatedAt, setMetricsUpdatedAt] = useState(""),
    [metricsReceivedAt, setMetricsReceivedAt] = useState(0),
    [staleClock, setStaleClock] = useState(() => Date.now()),
    [pollSeconds, setPollSeconds] = useState(4),
    [metricsBusy, setMetricsBusy] = useState(false),
    [activeBatch, setActiveBatch] = useState(
      () => sessionStorage.getItem("last-batch") ?? "",
    ),
    [batchProgress, setBatchProgress] = useState<Batch>();
  const [error, warn] = useState(""),
    [admission, allow] = useState(false),
    [loading, setLoading] = useState(false);
  const [slug, group] = hash.slice(1).split("/");
  const page = pages.find((p) => p.id === slug) ?? pages[0];
  const category = pages.indexOf(page) < 3 ? "Workspace" : "Operations";
  const selected =
    jobs.find((j) => j.imageId === id) ??
    failureJobs.find((j) => j.imageId === id);
  const errors = workspace.failed || jobs.filter(failed).length;
  const open = (j: ImageJob) => choose(j.imageId);
  const version = useRef(0);
  const telemetryInFlight = useRef(false);
  const lastJobsSyncAt = useRef(0);
  const liveViewActive = page.id === "monitoring" || page.id === "upload";
  const needFullGallery = !live || page.id === "gallery";
  const needFailures = page.id === "failures";

  const applyMetricsSnapshot = useCallback(
    (m: Metrics, receivedMs: number) => {
      if (!live && feed === "delayed") {
        for (const series of Object.values(m.series)) {
          series.state = "stale";
          series.points = series.points.map((p) => ({
            ...p,
            at: new Date(Date.parse(p.at) - 600000).toISOString(),
          }));
        }
      }
      lastMetrics.current = { at: receivedMs, data: m };
      setMetrics(m);
      setMetricsUpdatedAt(m.observedAt);
      setMetricsReceivedAt(receivedMs);
      setStaleClock(receivedMs);
      setMetricsError("");
      setLiveHistory((prev) => {
        const last = prev.at(-1);
        if (last && last.at === m.observedAt) return prev;
        const next: LiveSample = {
          at: m.observedAt,
          waiting: m.waiting,
          inFlight: m.inFlight,
          running: m.capacity.running,
          desired: m.capacity.desired,
          pending: m.capacity.pending,
        };
        return [...prev.slice(-119), next];
      });
    },
    [feed],
  );

  const refresh = useCallback(
    async function load(manual = false) {
      const current = ++version.current;
      if (manual) setLoading(true);
      try {
        const fetchMetrics =
          !live ||
          manual ||
          liveViewActive ||
          Date.now() - lastMetrics.current.at >= 60000;
        const [catalogRes, mRes, h] = await Promise.all([
          needFailures
            ? Promise.all([
                needFullGallery ? collect(client) : client.list(false).then((p) => p.items),
                client.list(false),
                collect(client, true),
              ]).then(([allRows, firstPage, failRows]) => ({
                rows: allRows,
                failures: failRows,
                summary: firstPage.workspace ?? summarizeJobs(allRows),
              }))
            : needFullGallery
              ? Promise.all([client.list(false), collect(client)]).then(
                  ([firstPage, allRows]) => ({
                    rows: allRows,
                    failures: [] as ImageJob[],
                    summary: firstPage.workspace ?? summarizeJobs(allRows),
                  }),
                )
              : client.list(false).then((firstPage) => ({
                  rows: firstPage.items,
                  failures: [] as ImageJob[],
                  summary:
                    firstPage.workspace ?? summarizeJobs(firstPage.items),
                })),
          fetchMetrics
            ? client
                .metrics()
                .then((data) => ({ ok: true as const, data }))
                .catch((err) => ({ ok: false as const, err }))
            : Promise.resolve(
                lastMetrics.current.data
                  ? { ok: true as const, data: lastMetrics.current.data }
                  : { ok: false as const, err: undefined },
              ),
          client.health(),
        ]);
        if (current !== version.current) return;
        lastJobsSyncAt.current = Date.now();
        setJobs(catalogRes.rows);
        if (needFailures) setFailureJobs(catalogRes.failures);
        setWorkspace(catalogRes.summary);
        setLoaded(true);
        if (mRes.ok) {
          applyMetricsSnapshot(mRes.data, Date.now());
        } else if (mRes.err) {
          setMetricsError(
            mRes.err instanceof ApiError && mRes.err.status === 403
              ? "Monitoring requires an operator account."
              : mRes.err instanceof ApiError
                ? mRes.err.message
                : "Could not refresh AWS telemetry.",
          );
        }
        allow(h.admission === "open");
        warn("");
        if (!live && catalogRes.rows.some(active))
          void resume(load).catch(() =>
            warn("Processing stopped. Check local storage and refresh."),
          );
      } catch (err) {
        if (live) allow(false);
        warn(
          live
            ? err instanceof ApiError
              ? err.message
              : "Could not load your images. Check your connection and refresh."
            : "Could not read local data. Enable browser storage and refresh.",
        );
      } finally {
        if (manual) setTimeout(() => setLoading(false), 500);
      }
    },
    [applyMetricsSnapshot, feed, liveViewActive, needFailures, needFullGallery],
  );

  // Dedicated single-flight telemetry poller decoupled from slow gallery pagination
  // so SQS queue depth, ECS capacity and autoscaling stay genuinely live every 4-5s.
  const pollTelemetry = useCallback(async () => {
    if (telemetryInFlight.current) return;
    telemetryInFlight.current = true;
    setMetricsBusy(true);
    try {
      if (live) await ensureSession().catch(() => undefined);
      const [mRes, hRes, bRes] = await Promise.allSettled([
        client.metrics(),
        client.health(),
        activeBatch ? client.progress(activeBatch) : Promise.resolve(undefined),
      ]);
      const nowMs = Date.now();
      if (mRes.status === "fulfilled") {
        applyMetricsSnapshot(mRes.value, nowMs);
      } else {
        const err = mRes.reason;
        setMetricsError(
          err instanceof ApiError && err.status === 403
            ? "Monitoring requires an operator account."
            : err instanceof ApiError
              ? err.message
              : "Could not reach live AWS telemetry.",
        );
      }
      if (hRes.status === "fulfilled") {
        allow(hRes.value.admission === "open");
      }
      if (bRes.status === "fulfilled" && bRes.value) {
        setBatchProgress(bRes.value);
      }
      if (nowMs - lastJobsSyncAt.current >= 15000) {
        lastJobsSyncAt.current = nowMs;
        void client
          .list(false)
          .then((firstPage) => {
            if (firstPage.workspace) setWorkspace(firstPage.workspace);
            if (!live) {
              return collect(client).then((rows) => {
                setJobs(rows);
                setLoaded(true);
                if (rows.some(active)) void resume(() => void refresh());
              });
            }
            setJobs((prev) => (prev.length <= 50 ? firstPage.items : prev));
            setLoaded(true);
            return undefined;
          })
          .catch(() => undefined);
      }
    } finally {
      telemetryInFlight.current = false;
      setMetricsBusy(false);
    }
  }, [activeBatch, applyMetricsSnapshot, refresh]);
  useEffect(() => {
    function navigate() {
      route(location.hash);
      toggle(false);
      choose("");
      window.scrollTo(0, 0);
    }
    window.addEventListener("hashchange", navigate);
    return () => window.removeEventListener("hashchange", navigate);
  }, []);
  useEffect(() => {
    document.title = page.name + " · PixelFlow";
  }, [page]);
  const busy = jobs.some(active);
  useEffect(() => {
    void refresh();
    function visible() {
      if (!document.hidden) {
        if (live) void ensureSession().catch(() => undefined);
        if (liveViewActive) void pollTelemetry();
        else void refresh();
      }
    }
    const timer = liveViewActive
      ? undefined
      : setInterval(visible, busy ? (live ? 3000 : 650) : 60000);
    document.addEventListener("visibilitychange", visible);
    return () => {
      if (timer !== undefined) clearInterval(timer);
      document.removeEventListener("visibilitychange", visible);
    };
  }, [refresh, busy, liveViewActive, pollTelemetry]);

  useEffect(() => {
    if (!liveViewActive || pollSeconds <= 0) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const schedule = () => {
      if (cancelled) return;
      timer = setTimeout(async () => {
        if (cancelled) return;
        if (!document.hidden) {
          await pollTelemetry();
        }
        schedule();
      }, pollSeconds * 1000);
    };
    void pollTelemetry().finally(schedule);
    return () => {
      cancelled = true;
      if (timer !== undefined) clearTimeout(timer);
    };
  }, [liveViewActive, pollSeconds, pollTelemetry]);

  useEffect(() => {
    if (!liveViewActive || !metricsReceivedAt) return;
    const clock = setInterval(() => setStaleClock(Date.now()), 1000);
    return () => clearInterval(clock);
  }, [liveViewActive, metricsReceivedAt]);

  const staleSeconds =
    metricsReceivedAt > 0
      ? Math.max(0, Math.floor((staleClock - metricsReceivedAt) / 1000))
      : undefined;
  const sidebar = (
    <>
      <div className="brand">
        <img src="/mark.svg" alt="" width={36} />
        PixelFlow
        <button
          aria-label="Close menu"
          className="icon mobile"
          onClick={() => toggle(false)}
        >
          <X />
        </button>
      </div>
      <nav>
        {pages.map((p, i) => (
          <div key={p.id}>
            {(i === 0 || i === 3) && (
              <p>{i === 0 ? "Workspace" : "Operations"}</p>
            )}
            <a
              href={"#" + p.id}
              aria-current={page === p ? "page" : undefined}
              onClick={() => toggle(false)}
            >
              <p.icon />
              {p.name}
              {i === 4 && errors > 0 && (
                <span className="counter">{errors}</span>
              )}
            </a>
          </div>
        ))}
      </nav>
      <div className="bottom">
        {live ? (
          <>
            <div className="localinfo">
              <Database />
              <div>
                <strong>AWS Mumbai</strong>
                <small>
                  {admission ? "Accepting uploads" : "Uploads paused"}
                </small>
              </div>
            </div>
            <button onClick={signOut}>Sign out</button>
          </>
        ) : (
          <>
            <div className="localinfo">
              <HardDrive />
              <div>
                <strong>Local storage</strong>
                <small>Saved in this browser</small>
              </div>
            </div>
            <button
              onClick={() => {
                toggle(false);
                showSettings(true);
              }}
            >
              <Settings2 />
              Demo settings
            </button>
          </>
        )}
      </div>
    </>
  );
  const close = () => {
    showSettings(false);
    confirm(false);
  };
  return (
    <div className={"shell " + (fold ? "fold" : "")}>
      <a
        className="skip"
        href="#content"
        onClick={(e) => {
          e.preventDefault();
          document.getElementById("content")?.focus();
        }}
      >
        Skip to content
      </a>
      <aside>{sidebar}</aside>
      {menu && (
        <Dialog close={() => toggle(false)} title="Navigation">
          <div className="drawer">{sidebar}</div>
        </Dialog>
      )}
      <div className="workspace">
        <header>
          <button
            className="icon desktop"
            aria-label="Toggle sidebar"
            aria-expanded={!fold}
            onClick={() => collapse(!fold)}
          >
            <PanelLeft />
          </button>
          <button
            className="icon mobile"
            aria-label="Open menu"
            onClick={() => toggle(true)}
          >
            <Menu />
          </button>
          <span className="divider" />
          <span className="crumb">
            {category}
            <ChevronRight size={15} />
          </span>
          <b>{page.name}</b>
          {live ? (
            <button className="demo-tag" onClick={signOut}>
              Sign out
            </button>
          ) : (
            <button className="demo-tag" onClick={() => showSettings(true)}>
              <FlaskConical size={14} />
              Local demo
            </button>
          )}
          <button
            className="icon"
            title="Refresh"
            aria-label="Refresh data"
            disabled={loading}
            onClick={() => refresh(true)}
          >
            <RefreshCw className={loading ? "animate-spin" : ""} />
          </button>
        </header>
        <main id="content" tabIndex={-1}>
          <div className="heading">
            <div>
              <h1>{page.name}</h1>
              <p>{page.sub}</p>
            </div>
            {["overview", "gallery", "failures"].includes(page.id) && (
              <a className="primary" href="#upload">
                <ArrowUpFromLine />
                Upload images
              </a>
            )}
          </div>
          {error && (
            <p className="notice red" role="alert">
              {error}
            </p>
          )}
          {!loaded && !error && <p role="status">Opening your workspace…</p>}
          {loaded && (
            <>
              {page.id === "overview" && (
                <Overview
                  jobs={jobs}
                  workspace={workspace}
                  metrics={feed === "denied" ? undefined : metrics}
                  open={open}
                />
              )}
              <div hidden={page.id !== "upload"} className="upload-container">
                <Upload
                  jobs={jobs}
                  refresh={refresh}
                  admitted={admission && !paused}
                  open={open}
                  visible={page.id === "upload"}
                  metrics={feed === "denied" ? undefined : metrics}
                  workspace={workspace}
                  liveHistory={liveHistory}
                  batchProgress={batchProgress}
                  onBatchChange={(idValue) => {
                    setActiveBatch(idValue);
                    if (!idValue) setBatchProgress(undefined);
                  }}
                  onBatchProgress={(progress) => setBatchProgress(progress)}
                  lastUpdated={metricsUpdatedAt || metrics?.observedAt}
                  staleSeconds={staleSeconds}
                  pollSeconds={pollSeconds}
                  onPollChange={setPollSeconds}
                  onRefreshNow={() => void pollTelemetry()}
                  refreshing={loading || metricsBusy}
                  apiError={
                    feed === "denied"
                      ? "Simulated operator telemetry disabled."
                      : metricsError
                  }
                  isLive={live}
                />
              </div>
              {(page.id === "gallery" || page.id === "failures") && (
                <Gallery
                  key={page.id}
                  jobs={page.id === "failures" ? failureJobs : jobs}
                  group={group}
                  open={open}
                  onlyFailures={page.id === "failures"}
                />
              )}
              {page.id === "monitoring" &&
                (!metrics || feed === "denied" ? (
                  <p role="alert" className="notice red">
                    {live
                      ? metricsError ||
                        "Monitoring requires an operator account and available metrics."
                      : "Simulated access denied. An operator account is required to view monitoring."}
                  </p>
                ) : (
                  <Monitoring
                    metrics={metrics}
                    jobs={jobs}
                    workspace={workspace}
                    liveHistory={liveHistory}
                    admitted={admission && !paused}
                    lastUpdated={metricsUpdatedAt || metrics.observedAt}
                    staleSeconds={staleSeconds}
                    pollSeconds={pollSeconds}
                    onPollChange={setPollSeconds}
                    onRefreshNow={() => void pollTelemetry()}
                    refreshing={loading || metricsBusy}
                    apiError={metricsError}
                    isLive={live}
                  />
                ))}
              {page.id === "benchmarks" && <Benchmarks />}
            </>
          )}
        </main>
      </div>
      {selected && (
        <Detail
          key={selected.imageId}
          job={selected}
          close={() => choose("")}
          refresh={refresh}
        />
      )}
      {!live && settings && (
        <Dialog title="Demo settings" close={close}>
          <p className="explain">
            <Database />
            Your uploads and thumbnails stay in this browser. Sample photos and
            simulated pipeline metrics are included for practice. Benchmarks use
            archived AWS results.
          </p>
          <label className="flex gap-2 items-center justify-between mb-4">
            Monitoring scenario
            <select value={feed} onChange={(e) => setFeed(e.target.value)}>
              <option value="current">Current</option>
              <option value="delayed">10 min delay</option>
              <option value="denied">Access denied</option>
            </select>
          </label>
          <label className="flex gap-2 items-center">
            <input
              type="checkbox"
              checked={paused}
              onChange={(e) => pause(e.target.checked)}
            />
            Pause new uploads
          </label>
          <p className="explain">
            <ImageIcon />
            Clearing uploads removes your local files and their thumbnails.
            Sample photos stay available.
          </p>
          {clear ? (
            <div className="flex gap-2">
              <button
                className="primary danger"
                onClick={async () => {
                  await removeLocal();
                  sessionStorage.removeItem("last-batch");
                  location.reload();
                }}
              >
                Confirm removal
              </button>
              <button className="secondary" onClick={close}>
                Cancel
              </button>
            </div>
          ) : (
            <button
              className="secondary"
              disabled={busy || !jobs.some((j) => j.worker === "browser-local")}
              onClick={() => confirm(true)}
            >
              Clear local uploads
            </button>
          )}
        </Dialog>
      )}
    </div>
  );
}
function Session() {
  const [phase, set] = useState<"checking" | "login" | "error" | "ready">(
    "checking",
  );
  useEffect(() => {
    const unsubscribe = onSessionExpired(() => set("login"));
    void authenticate()
      .then((ok) => set(ok ? "ready" : "login"))
      .catch(() => set("error"));
    return unsubscribe;
  }, []);
  if (phase === "ready") return <App />;
  return (
    <div className="min-h-screen grid place-items-center p-6">
      <section className="card p-10 max-w-md">
        <div className="flex items-center gap-3 text-2xl font-bold mb-8">
          <img width={44} src="/mark.svg" alt="" />
          PixelFlow
        </div>
        <h1>Your image workspace</h1>
        <p className="muted my-4">
          Upload images, follow each job and download JPEG thumbnails from AWS.
        </p>
        {phase === "error" && (
          <p role="alert" className="notice red">
            Sign-in was interrupted. Please try again.
          </p>
        )}
        <button
          className="primary w-full mt-4"
          disabled={phase === "checking"}
          onClick={() => void signIn().catch(() => set("error"))}
        >
          {phase === "checking" ? "Checking sign-in…" : "Sign in with Cognito"}
        </button>
        <p className="muted mt-5">Private workspace · Mumbai</p>
      </section>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(
  live ? <Session /> : <App />,
);
