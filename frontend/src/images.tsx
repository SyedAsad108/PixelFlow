import { useEffect, useState, useRef, type ReactNode } from "react";
import {
  ArrowRight,
  ChevronRight,
  CircleCheck,
  Download,
  ImageOff,
  LoaderCircle,
  Search,
  X,
} from "lucide-react";
import { client, live } from "./adapter";
import {
  active,
  dimensions,
  failed,
  size,
  stamp,
  statusLabel,
  errText,
  short,
  type ImageJob,
} from "./types";

export function Dialog({
  title,
  close,
  children,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const node = ref.current!;
    node.showModal();
    return () => node.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={title}
      onCancel={close}
      onClick={(e) => {
        if (e.target === ref.current) close();
      }}
    >
      <div className="dialogbody">
        <div className="flex items-center justify-between gap-3">
          <h2 className="break-all">{title}</h2>
          <button className="icon" onClick={close} aria-label="Close">
            <X size={20} />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  );
}
function usePreview(job: ImageJob, original: boolean) {
  const [src, set] = useState<string>();
  useEffect(() => {
    if (!original && job.status !== "COMPLETED") return;
    let disposed = false,
      url = "";
    client
      .media(job, original)
      .then((blob) => {
        if (!disposed) {
          url = URL.createObjectURL(blob);
          set(url);
        }
      })
      .catch(() => {
        if (!disposed) set("");
      });
    return () => {
      disposed = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [job.imageId, job.status, original]);
  return src;
}
function Preview({
  job,
  original = false,
}: {
  job: ImageJob;
  original?: boolean;
}) {
  const src = usePreview(job, original);
  const [broken, set] = useState(false);
  return (
    <div className="preview">
      {failed(job) || src === "" || broken ? (
        <ImageOff aria-label="Preview unavailable" />
      ) : src ? (
        <img
          src={src}
          alt={original ? "Original" : "Thumbnail"}
          onError={() => set(true)}
        />
      ) : (
        <LoaderCircle className="animate-spin" aria-label="Preparing" />
      )}
    </div>
  );
}
export function Badge({ job }: { job: ImageJob }) {
  return (
    <span
      className={
        "badge " + (failed(job) ? "red" : active(job) ? "amber" : "green")
      }
    >
      <i />
      {statusLabel[job.status]}
    </span>
  );
}
export function Detail({ job, close }: { job: ImageJob; close: () => void }) {
  const thumb = usePreview(job, false);
  const complete = job.status === "COMPLETED";
  const stats: Record<string, string | number> = {
    "Original dimensions": dimensions(job.originalWidth, job.originalHeight),
    "Original size": size(job.originalSize),
    "Thumbnail dimensions": dimensions(job.thumbnailWidth, job.thumbnailHeight),
    "Thumbnail size": size(job.thumbnailSize),
    "Size reduction":
      job.thumbnailSize && job.originalSize
        ? ((1 - job.thumbnailSize / job.originalSize) * 100).toFixed(1) + "%"
        : "—",
    "Processing time":
      job.processingTimeMs != null ? job.processingTimeMs + " ms" : "—",
    Worker: job.worker ?? "Not reported",
    Attempts: job.attempts,
    Uploaded: stamp(job.uploadedAt),
    [failed(job) ? "Failed" : "Completed"]: stamp(
      job.failedAt ?? job.completedAt,
    ),
  };
  if (failed(job)) {
    stats["Error category"] = job.errorCode ?? "Unknown";
    stats["DLQ status"] = job.dlq ?? "Not reported";
  }
  return (
    <Dialog title={job.filename} close={close}>
      <div className="flex gap-2 items-center">
        <Badge job={job} />
        <span className="muted">
          {live
            ? "ECS Fargate"
            : job.worker === "browser-local"
              ? "Browser processing"
              : "Local demo"}
        </span>
      </div>
      {failed(job) ? (
        <p role="alert" className="notice red mt-4">
          {errText(job.errorCode)}
        </p>
      ) : (
        <div className="previews">
          {!live && (
            <figure>
              <Preview job={job} original />
              <figcaption>Original</figcaption>
            </figure>
          )}
          <figure>
            <Preview job={job} />
            <figcaption>JPEG thumbnail</figcaption>
          </figure>
        </div>
      )}
      <dl className="facts">
        {Object.entries(stats).map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
      <p className="mono break-all mt-4">Image ID · {job.imageId}</p>
      <p className="mono break-all mt-2">Batch ID · {job.batchId}</p>
      {complete &&
        (thumb ? (
          <a
            className="primary mt-5"
            href={thumb}
            download={job.filename.replace(/\.[^.]+$/, "") + "-thumb.jpg"}
          >
            <Download />
            Download thumbnail
          </a>
        ) : (
          <p className="muted mt-4">
            {thumb === "" ? "Thumbnail unavailable." : "Preparing download…"}
          </p>
        ))}
    </Dialog>
  );
}
type Collection = { jobs: ImageJob[]; open: (j: ImageJob) => void };
function Tile({
  job,
  open,
  compact,
}: {
  job: ImageJob;
  open: Collection["open"];
  compact: boolean;
}) {
  return (
    <button className="tile" onClick={() => open(job)}>
      <Preview job={job} />
      <div className="tile-name">
        <span className="truncate">{job.filename}</span>
        {job.status === "COMPLETED" && (
          <CircleCheck size={16} aria-label="Completed" />
        )}
      </div>
      {!compact && (
        <div className="tile-meta">
          <Badge job={job} />
          {size(job.originalSize)}
        </div>
      )}
    </button>
  );
}
export function Recent({ jobs, open }: Collection) {
  return (
    <section className="card pad recent">
      <div className="flex justify-between items-center">
        <h2>Recent images</h2>
        <a href="#gallery" className="action">
          View gallery <ArrowRight size={15} />
        </a>
      </div>
      <div className="tiles">
        {jobs.slice(0, 5).map((job) => (
          <Tile key={job.imageId} compact job={job} open={open} />
        ))}
      </div>
    </section>
  );
}
export function Batches({ jobs }: { jobs: ImageJob[] }) {
  const groups = [...new Set(jobs.map((j) => j.batchId))].slice(0, 4);
  return (
    <section className="card pad">
      <h2>Batch progress</h2>
      {groups.map((batch) => {
        const group = jobs.filter((j) => j.batchId === batch);
        const waiting = group.filter((j) => j.status === "PENDING").length,
          processing = group.filter(active).length - waiting;
        const done = group.length - waiting - processing;
        const errors = group.filter(failed).length;
        return (
          <a key={batch} href={"#gallery/" + batch} className="batch-row">
            <div>
              <strong>Batch {short(batch)}</strong>
              <p>
                {waiting} pending · {processing} processing · {errors} failed
              </p>
            </div>
            <progress
              value={done}
              max={group.length}
              aria-label="Batch progress"
            />
            <span>
              {done} / {group.length} finished
            </span>
            <ChevronRight size={16} />
          </a>
        );
      })}
    </section>
  );
}
export function Gallery({
  jobs,
  open,
  group,
  onlyFailures = false,
}: Collection & { group?: string; onlyFailures?: boolean }) {
  const [search, change] = useState(""),
    [status, filter] = useState(""),
    [page, setPage] = useState(0);
  const source = onlyFailures ? jobs.filter(failed) : jobs;
  const filtered = source.filter(
    (j) =>
      (!status || status === j.status) &&
      (!group || j.batchId === group) &&
      j.filename.toLowerCase().includes(search.trim().toLowerCase()),
  );
  const last = Math.max(0, Math.ceil(filtered.length / 12) - 1);
  const current = Math.min(page, last);
  const show = filtered.slice(current * 12, current * 12 + 12);
  const route = onlyFailures ? "#failures" : "#gallery";
  return (
    <>
      <div className="filters">
        <label className="search">
          <Search size={17} />
          <input
            type="search"
            aria-label="Search images"
            placeholder="Search by filename"
            value={search}
            onChange={(e) => {
              setPage(0);
              change(e.target.value);
            }}
          />
        </label>
        {!onlyFailures && (
          <select
            aria-label="Filter by status"
            value={status}
            onChange={(e) => {
              setPage(0);
              filter(e.target.value);
            }}
          >
            <option value="">All statuses</option>
            {Object.entries(statusLabel).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
        )}
        <select
          aria-label="Filter by batch"
          value={group ?? ""}
          onChange={(e) => {
            setPage(0);
            location.hash =
              route + (e.target.value ? "/" + e.target.value : "");
          }}
        >
          <option value="">All batches</option>
          {[...new Set(source.map((j) => j.batchId))].map((id) => (
            <option key={id} value={id}>
              Batch {short(id)}
            </option>
          ))}
        </select>
      </div>
      {!show.length ? (
        <div className="card empty">
          <ImageOff />
          <h2>No matching images</h2>
          <button
            className="action"
            onClick={() => {
              change("");
              filter("");
              location.hash = route;
            }}
          >
            Clear filters
          </button>
        </div>
      ) : onlyFailures ? (
        <section className="card pad">
          {show.map((j) => (
            <button className="failure" key={j.imageId} onClick={() => open(j)}>
              <span className="picture red">
                <ImageOff />
              </span>
              <span className="min-w-0">
                <strong className="break-all">{j.filename}</strong>
                <small>{errText(j.errorCode)}</small>
                <small>
                  {stamp(j.failedAt)} · {j.attempts} attempts · Batch{" "}
                  {short(j.batchId)}
                </small>
              </span>
              <Badge job={j} />
              <ChevronRight size={18} />
            </button>
          ))}
        </section>
      ) : (
        <div className="tiles gallery">
          {show.map((job) => (
            <Tile job={job} key={job.imageId} compact={false} open={open} />
          ))}
        </div>
      )}
      <div className="flex justify-between items-center">
        <span className="muted">{filtered.length} images</span>
        {last > 0 && (
          <div className="flex items-center gap-3">
            <button
              className="secondary"
              disabled={!current}
              onClick={() => setPage(current - 1)}
            >
              Previous
            </button>
            <span>
              {current + 1} / {last + 1}
            </span>
            <button
              className="secondary"
              disabled={current === last}
              onClick={() => setPage(current + 1)}
            >
              Next
            </button>
          </div>
        )}
      </div>
    </>
  );
}
