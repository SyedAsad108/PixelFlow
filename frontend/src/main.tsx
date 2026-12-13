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
import { collect } from "./client";
import { demo, removeLocal, resume } from "./demo";
import { active, failed, type ImageJob, type Metrics } from "./types";
import { Graph, Monitoring, Pipeline, Spark } from "./charts";
import { Batches, Detail, Dialog, Gallery, Recent } from "./images";
import { Upload } from "./upload";
import { Benchmarks } from "./bench";
const pages = [
  {
    id: "overview",
    name: "Overview",
    icon: LayoutDashboard,
    sub: "Local image totals and simulated pipeline activity.",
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
    sub: "Browse originals, inspect metadata and download thumbnails.",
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
function Overview({
  jobs,
  metrics,
  open,
}: {
  jobs: ImageJob[];
  metrics?: Metrics;
  open: (j: ImageJob) => void;
}) {
  const finished = jobs.filter((j) => j.status === "COMPLETED").length,
    errors = jobs.filter(failed).length;
  const cards = [
    {
      label: "Total images",
      value: jobs.length,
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
              <Spark values={c.trend} />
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
          Simulated access denied. Pipeline metrics require an operator account.
        </p>
      )}
      <Recent jobs={jobs} open={open} />
      <Batches jobs={jobs} />
    </>
  );
}
function App() {
  const [hash, route] = useState(location.hash),
    [menu, toggle] = useState(false),
    [fold, collapse] = useState(false);
  const [settings, showSettings] = useState(false),
    [clear, confirm] = useState(false);
  const [feed, setFeed] = useState("current"),
    [paused, pause] = useState(false);
  const [id, choose] = useState(""),
    [jobs, setJobs] = useState<ImageJob[]>([]),
    [metrics, setMetrics] = useState<Metrics>();
  const [error, warn] = useState(""),
    [admission, allow] = useState(false),
    [loading, setLoading] = useState(false);
  const [slug, group] = hash.slice(1).split("/");
  const page = pages.find((p) => p.id === slug) ?? pages[0];
  const category = pages.indexOf(page) < 3 ? "Workspace" : "Operations";
  const selected = jobs.find((j) => j.imageId === id);
  const errors = jobs.filter(failed).length;
  const open = (j: ImageJob) => choose(j.imageId);
  const version = useRef(0);
  const refresh = useCallback(
    async function load(manual = false) {
      const current = ++version.current;
      if (manual) setLoading(true);
      try {
        const [rows, m, h] = await Promise.all([
          collect(demo),
          demo.metrics(),
          demo.health(),
        ]);
        if (current !== version.current) return;
        if (feed === "delayed") {
          for (const series of Object.values(m.series)) {
            series.state = "stale";
            series.points = series.points.map((p) => ({
              ...p,
              at: new Date(Date.parse(p.at) - 600000).toISOString(),
            }));
          }
        }
        setJobs(rows);
        setMetrics(m);
        allow(h.admission === "open");
        warn("");
        if (rows.some(active))
          void resume(load).catch(() =>
            warn("Processing stopped. Check local storage and refresh."),
          );
      } catch {
        warn("Could not read local data. Enable browser storage and refresh.");
      } finally {
        if (manual) setTimeout(() => setLoading(false), 500);
      }
    },
    [feed],
  );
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
      if (!document.hidden) void refresh();
    }
    const timer = setInterval(visible, busy ? 650 : 60000);
    document.addEventListener("visibilitychange", visible);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", visible);
    };
  }, [refresh, busy]);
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
          <button className="demo-tag" onClick={() => showSettings(true)}>
            <FlaskConical size={14} />
            Local demo
          </button>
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
          {!metrics && !error && <p role="status">Opening your workspace…</p>}
          {metrics && (
            <>
              {page.id === "overview" && (
                <Overview
                  jobs={jobs}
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
                />
              </div>
              {(page.id === "gallery" || page.id === "failures") && (
                <Gallery
                  key={page.id}
                  jobs={jobs}
                  group={group}
                  open={open}
                  onlyFailures={page.id === "failures"}
                />
              )}
              {page.id === "monitoring" &&
                (feed === "denied" ? (
                  <p role="alert" className="notice red">
                    Simulated access denied. An operator account is required to
                    view monitoring.
                  </p>
                ) : (
                  <Monitoring metrics={metrics} />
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
        />
      )}
      {settings && (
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
createRoot(document.getElementById("root")!).render(<App />);
