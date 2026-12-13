import { useEffect, useMemo, useRef, useState, type DragEvent } from "react";
import {
  ArrowRight,
  CloudUpload,
  FileImage,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { prepare, validate } from "./client";
import { client, live } from "./adapter";
import { ApiError } from "./client";
import {
  active,
  failed,
  short,
  size,
  statusLabel,
  type Batch,
  type ImageJob,
  type LiveSample,
  type Metrics,
} from "./types";
import { Badge } from "./images";
import {
  LiveDualGraph,
  LivePipelineFour,
  ScalingEventsCard,
  TelemetryStatusBar,
} from "./charts";

type Entry = { file: File; error?: string; percent: number; id?: string };

function FileThumb({ file }: { file: File }) {
  const url = useMemo(() => URL.createObjectURL(file), [file]);
  useEffect(() => () => URL.revokeObjectURL(url), [url]);
  return (
    <div className="thumb-chip" title={file.name}>
      <img src={url} alt={file.name} />
      <span>{file.name}</span>
    </div>
  );
}

export function Upload({
  jobs,
  refresh,
  admitted,
  open,
  visible = true,
  metrics,
  liveHistory = [],
  batchProgress,
  onBatchChange,
  lastUpdated,
  staleSeconds,
  pollSeconds = 4,
  onPollChange,
  onRefreshNow,
  refreshing = false,
  apiError = "",
  isLive = live,
}: {
  jobs: ImageJob[];
  refresh: () => void;
  admitted: boolean;
  open: (j: ImageJob) => void;
  visible?: boolean;
  metrics?: Metrics;
  liveHistory?: LiveSample[];
  batchProgress?: Batch;
  onBatchChange?: (batchId: string) => void;
  lastUpdated?: string;
  staleSeconds?: number;
  pollSeconds?: number;
  onPollChange?: (seconds: number) => void;
  onRefreshNow?: () => void;
  refreshing?: boolean;
  apiError?: string;
  isLive?: boolean;
}) {
  const [files, update] = useState<Entry[]>([]);
  const [busy, setBusy] = useState(false),
    [over, drag] = useState(false),
    [error, warn] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const [batch, setBatch] = useState(
    () => sessionStorage.getItem("last-batch") ?? "",
  );
  const keys = useRef<string[]>([]);
  const sent =
    files.length > 0 &&
    files.every((e) => e.id || e.error) &&
    files.some((e) => e.id);
  const group = jobs.filter((j) => j.batchId === batch);
  const done = group.filter((j) => !active(j)).length;

  function add(list: FileList | null) {
    if (!list?.length || busy) return;
    const next = [
      ...(sent ? [] : files),
      ...Array.from(list).map((file) => ({
        file,
        percent: 0,
        error: validate(file),
      })),
    ];
    if (next.length > 1000) {
      warn(
        live
          ? "Choose up to 1,000 files per batch."
          : "Choose up to 1,000 files per local batch.",
      );
      return;
    }
    warn("");
    keys.current = [];
    setBatch("");
    onBatchChange?.("");
    update(next);
  }
  function drop(e: DragEvent) {
    e.preventDefault();
    drag(false);
    add(e.dataTransfer.files);
  }
  async function start() {
    warn("");
    setBusy(true);
    const valid = files.flatMap((f, index) => (f.error ? [] : [index]));
    const chunks: { offset: number; indices: number[] }[] = [];
    for (let offset = 0; offset < valid.length; offset += 25) {
      const indices = valid.slice(offset, offset + 25);
      if (!indices.every((i) => files[i].id)) chunks.push({ offset, indices });
    }
    let groupId = batch || undefined;
    const runChunk = async (chunk: { offset: number; indices: number[] }) => {
      keys.current[chunk.offset] ??= crypto.randomUUID();
      const prepared = [];
      for (const index of chunk.indices)
        prepared.push(await prepare(files[index].file));
      const tickets = await client.transfer(
        prepared,
        keys.current[chunk.offset],
        groupId,
        (n, percent) =>
          update((items) =>
            items.map((f, i) =>
              i === chunk.indices[n] ? { ...f, percent } : f,
            ),
          ),
      );
      groupId = tickets[0].batchId;
      sessionStorage.setItem("last-batch", groupId);
      setBatch(groupId);
      onBatchChange?.(groupId);
      update((items) =>
        items.map((f, i) =>
          chunk.indices.includes(i)
            ? { ...f, id: tickets[chunk.indices.indexOf(i)].imageId }
            : f,
        ),
      );
      refresh();
      onRefreshNow?.();
      if (live) window.setTimeout(() => onRefreshNow?.(), 2000);
    };
    try {
      if (!groupId && chunks.length) {
        await runChunk(chunks.shift()!);
      }
      // Serialize same-batch reservations to avoid DynamoDB anchor conflicts while
      // httpClient uploads up to 4 S3 objects concurrently per chunk.
      for (const next of chunks) {
        await runChunk(next);
      }
    } catch (err) {
      warn(
        live
          ? err instanceof ApiError
            ? err.message
            : "Transfer interrupted. Check your connection and retry."
          : "Transfer interrupted. Check browser storage and retry the same selection.",
      );
    } finally {
      setBusy(false);
    }
  }
  const count = files.filter((f) => !f.error).length;
  const uploaded = files.filter((f) => f.id).length;
  const validEntries = files.filter((f) => !f.error);
  const transferPercent = count
    ? Math.round(
        validEntries.reduce((sum, entry) => sum + entry.percent, 0) / count,
      )
    : 0;
  const previewable = validEntries.slice(0, 12);
  const useBatchLive =
    !!batch && !!batchProgress && batchProgress.batchId === batch;
  const liveCompleted = useBatchLive
    ? batchProgress.counts.COMPLETED
    : jobs.filter((j) => j.status === "COMPLETED").length;
  const liveFailed = useBatchLive
    ? batchProgress.counts.FAILED +
      batchProgress.counts.UPLOAD_FAILED +
      batchProgress.counts.EXPIRED
    : jobs.filter(failed).length;
  const liveProcessing = useBatchLive
    ? batchProgress.counts.PENDING +
      batchProgress.counts.PROCESSING +
      batchProgress.counts.RETRYING
    : jobs.filter(active).length;
  const pipelineStale =
    Boolean(apiError) ||
    !metrics ||
    (staleSeconds !== undefined && staleSeconds >= 12);

  return (
    <div className="infra-dash upload-command">
      {visible && (
        <TelemetryStatusBar
          isLive={isLive}
          lastUpdated={lastUpdated ?? metrics?.observedAt}
          staleSeconds={staleSeconds}
          pollSeconds={pollSeconds}
          onPollChange={onPollChange}
          onRefreshNow={onRefreshNow}
          refreshing={refreshing}
          apiError={apiError}
        />
      )}

      <section className="card pad upload-studio">
        <div
          className={"drop " + (over ? "over" : "")}
          onDragOver={(e) => {
            e.preventDefault();
            drag(true);
          }}
          onDragLeave={() => drag(false)}
          onDrop={drop}
        >
          <span className="picture purple">
            <CloudUpload />
          </span>
          <h2>Drop images here</h2>
          <p>JPEG, PNG or WebP · Up to 25 MiB per image</p>
          <input
            ref={input}
            hidden
            type="file"
            accept="image/jpeg,image/png,image/webp"
            multiple
            onChange={(e) => {
              add(e.target.files);
              e.target.value = "";
            }}
          />
          <button
            className="secondary"
            disabled={busy}
            onClick={() => input.current?.click()}
          >
            Choose files
          </button>
        </div>
        <div className="flex items-center justify-between gap-2 flex-wrap mt-4">
          <p className="muted">
            {live
              ? "Private S3 upload · Maximum 16 million pixels per image · Up to 1,000 files per batch"
              : "Local demo · Files stay in this browser until you clear local uploads."}
          </p>
          {metrics && (
            <span className="dash-bounds">
              CloudWatch CPU{" "}
              {metrics.series.cpuPercent.points.at(-1)?.value !== undefined
                ? `${metrics.series.cpuPercent.points.at(-1)!.value.toFixed(1)}%`
                : "—"}{" "}
              · Mem{" "}
              {metrics.series.memoryPercent.points.at(-1)?.value !== undefined
                ? `${metrics.series.memoryPercent.points.at(-1)!.value.toFixed(1)}%`
                : "—"}
            </span>
          )}
        </div>
        {!admitted && (
          <p role="alert" className="notice amber">
            New uploads are paused.
          </p>
        )}
        {error && (
          <p role="alert" className="notice red">
            {error}
          </p>
        )}
        {!!files.length && (
          <>
            <div className="flex items-center justify-between mt-6 mb-2 gap-2 flex-wrap">
              <h2>
                {files.length} selected
                {count > 0 && (busy || uploaded > 0)
                  ? ` · ${uploaded} of ${count} uploaded (${transferPercent}%)`
                  : ""}
              </h2>
              <button
                className="action"
                disabled={busy}
                onClick={() => {
                  update([]);
                  warn("");
                  keys.current = [];
                }}
              >
                Clear selection
              </button>
            </div>
            {count > 0 && (busy || uploaded > 0) && (
              <progress
                aria-label="Overall upload progress"
                max="100"
                value={transferPercent}
                className="mb-3"
              />
            )}
            {previewable.length > 0 && (
              <div className="preview-strip">
                {previewable.map((entry, idx) => (
                  <FileThumb key={entry.file.name + idx} file={entry.file} />
                ))}
                {validEntries.length > previewable.length && (
                  <div className="thumb-more">
                    +{validEntries.length - previewable.length} more
                  </div>
                )}
              </div>
            )}
            <div className="file-list-scroll">
              {files.map((entry, i) => (
                <div key={i} className="file-row">
                  <FileImage size={20} />
                  <div className="grow min-w-0">
                    <strong className="block truncate">{entry.file.name}</strong>
                    <small>{size(entry.file.size)}</small>
                    {entry.error ? (
                      <p className="text-rose-400" role="alert">
                        {entry.error}
                      </p>
                    ) : (
                      (busy || entry.id) && (
                        <progress
                          aria-label={"Transfer " + entry.file.name}
                          max="100"
                          value={entry.percent}
                        />
                      )
                    )}
                  </div>
                  {entry.id || busy ? (
                    <span>{entry.percent}%</span>
                  ) : (
                    <button
                      aria-label={"Remove " + entry.file.name}
                      className="icon"
                      onClick={() => {
                        update(files.filter((_, n) => n !== i));
                        keys.current = [];
                      }}
                    >
                      <Trash2 size={16} />
                    </button>
                  )}
                </div>
              ))}
            </div>
            {!sent && (
              <button
                disabled={busy || count === 0 || !admitted}
                onClick={start}
                className="primary mt-5"
              >
                <UploadCloud />
                {busy
                  ? "Transferring…"
                  : error
                    ? "Retry transfer"
                    : "Upload " + count + " image" + (count === 1 ? "" : "s")}
              </button>
            )}
          </>
        )}
      </section>

      {visible && (
        <>
          <LivePipelineFour
            metrics={metrics}
            batchUploaded={
              useBatchLive ? batchProgress.total : uploaded || jobs.length
            }
            batchTotal={useBatchLive ? batchProgress.total : count}
            transferPercent={transferPercent}
            transferBusy={busy}
            completed={liveCompleted}
            failedCount={liveFailed}
            processing={liveProcessing}
            admitted={admitted}
            stale={pipelineStale}
          />

          {metrics ? (
            <div className="pair">
              <LiveDualGraph
                liveHistory={liveHistory}
                visibleSeries={metrics.series.visible}
                runningSeries={metrics.series.runningTasks}
              />
              <ScalingEventsCard metrics={metrics} />
            </div>
          ) : (
            <section className="card pad">
              <h2>Live queue &amp; worker telemetry</h2>
              <p className="muted mt-2">
                {apiError
                  ? "Telemetry unavailable for this session. Image uploads continue normally."
                  : "Loading live SQS, ECS and Application Auto Scaling metrics…"}
              </p>
            </section>
          )}
        </>
      )}

      {group.length > 0 && (
        <section className="card pad">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <h2>Batch {short(batch)}</h2>
            <a className="action" href={"#gallery/" + batch}>
              View batch <ArrowRight size={16} />
            </a>
          </div>
          <p className="mono break-all mt-3">{batch}</p>
          <p role="status" className="my-3">
            {done} of {group.length} processed · {group.filter(failed).length}{" "}
            failed
          </p>
          <progress
            value={done}
            max={group.length}
            aria-label="Processing progress"
          />
          <div className="file-list-scroll">
            {group.map((j) => (
              <button
                className="file-row"
                key={j.imageId}
                onClick={() => open(j)}
              >
                <span className="truncate mr-auto">{j.filename}</span>
                <Badge job={j} />
                <span className="sr-only">{statusLabel[j.status]}</span>
              </button>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
