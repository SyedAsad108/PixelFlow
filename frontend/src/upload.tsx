import { useEffect, useMemo, useRef, useState, type DragEvent } from "react";
import {
  ArrowRight,
  CloudUpload,
  FileImage,
  RotateCcw,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { prepare, validate } from "./client";
import { client, live } from "./adapter";
import { ApiError } from "./client";
import {
  active,
  DEFAULT_TRANSFORM,
  failed,
  formatTransformSummary,
  short,
  size,
  statusLabel,
  type Batch,
  type ImageJob,
  type LiveSample,
  type Metrics,
  type Transform,
  type TransferResult,
  type WorkspaceSummary,
} from "./types";
import { Badge } from "./images";
import {
  LiveDualGraph,
  LivePipelineFour,
  ScalingEventsCard,
  TelemetryStatusBar,
} from "./charts";

const CHUNK_SIZE = 50;
const MAX_BATCH_FILES = 10000;
const PREPARE_CONCURRENCY = 8;
const RENDER_ROW_CAP = 100;
const BATCH_META_KEY = "pf-batch-meta";

type EntryState = "queued" | "uploading" | "uploaded" | "failed";
type Entry = {
  file: File;
  error?: string;
  percent: number;
  id?: string;
  state: EntryState;
  uploadError?: string;
};

type StoredBatchMeta = {
  batchId: string;
  selectedCount: number;
  s3UploadedCount: number;
  failedCount: number;
};

function readStoredBatchMeta(batchId: string): StoredBatchMeta | undefined {
  if (!batchId) return undefined;
  try {
    const raw = sessionStorage.getItem(BATCH_META_KEY);
    if (!raw) return undefined;
    const parsed = JSON.parse(raw) as StoredBatchMeta;
    return parsed.batchId === batchId ? parsed : undefined;
  } catch {
    return undefined;
  }
}

function writeStoredBatchMeta(meta: StoredBatchMeta | null) {
  try {
    if (!meta || !meta.batchId) {
      sessionStorage.removeItem(BATCH_META_KEY);
      return;
    }
    sessionStorage.setItem(BATCH_META_KEY, JSON.stringify(meta));
  } catch {
    // Storage quota errors should never interrupt uploads.
  }
}

async function mapLimit<T, R>(
  items: T[],
  limit: number,
  worker: (item: T, index: number) => Promise<R>,
): Promise<R[]> {
  const out = new Array<R>(items.length);
  let cursor = 0;
  await Promise.all(
    Array.from({ length: Math.min(limit, items.length) }, async () => {
      while (true) {
        const i = cursor++;
        if (i >= items.length) return;
        out[i] = await worker(items[i], i);
      }
    }),
  );
  return out;
}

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
  workspace,
  liveHistory = [],
  batchProgress,
  onBatchChange,
  onBatchProgress,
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
  workspace?: WorkspaceSummary;
  liveHistory?: LiveSample[];
  batchProgress?: Batch;
  onBatchChange?: (batchId: string) => void;
  onBatchProgress?: (progress: Batch) => void;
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
  const [rowLimit, setRowLimit] = useState(RENDER_ROW_CAP);
  const [fileFilter, setFileFilter] = useState<
    "all" | "uploaded" | "failed" | "pending"
  >("all");
  const [transformOpen, setTransformOpen] = useState(false);
  const [formats, setFormats] = useState<("JPEG" | "PNG" | "WEBP")[]>(["JPEG"]);
  const [sizes, setSizes] = useState<number[]>([300]);
  const [quality, setQuality] = useState<number>(85);
  const [resizeMode, setResizeMode] = useState<"contain" | "crop">("contain");
  const [stripMetadata, setStripMetadata] = useState<boolean>(true);
  const input = useRef<HTMLInputElement>(null);
  const [batch, setBatch] = useState(
    () => sessionStorage.getItem("last-batch") ?? "",
  );
  const [storedMeta, setStoredMeta] = useState<StoredBatchMeta | undefined>(
    () => readStoredBatchMeta(sessionStorage.getItem("last-batch") ?? ""),
  );
  const keys = useRef<Record<string, string>>({});
  const progressMap = useRef<number[]>([]);
  const uploadedLocalCount = useMemo(
    () => files.filter((f) => f.state === "uploaded" && Boolean(f.id)).length,
    [files],
  );
  const uploadFailedLocalCount = useMemo(
    () => files.filter((f) => !f.error && f.state === "failed").length,
    [files],
  );
  const sentAll =
    files.length > 0 &&
    files.every((e) => e.state === "uploaded" || Boolean(e.error)) &&
    uploadedLocalCount > 0;

  const group = useMemo(
    () => (batch ? jobs.filter((j) => j.batchId === batch) : []),
    [jobs, batch],
  );
  const groupDone = group.filter((j) => !active(j)).length;

  function add(list: FileList | null) {
    if (!list?.length || busy) return;
    const next: Entry[] = [
      ...(sentAll ? [] : files),
      ...Array.from(list).map((file) => ({
        file,
        percent: 0,
        state: "queued" as const,
        error: validate(file),
      })),
    ];
    if (next.length > MAX_BATCH_FILES) {
      warn(
        live
          ? "Choose up to 10,000 files per batch."
          : "Choose up to 10,000 files per local batch.",
      );
      return;
    }
    warn("");
    keys.current = {};
    progressMap.current = Array(next.length).fill(0);
    setBatch("");
    sessionStorage.removeItem("last-batch");
    writeStoredBatchMeta(null);
    setStoredMeta(undefined);
    setRowLimit(RENDER_ROW_CAP);
    setFileFilter("all");
    onBatchChange?.("");
    update(next);
  }

  function drop(e: DragEvent) {
    e.preventDefault();
    drag(false);
    add(e.dataTransfer.files);
  }

  async function start(retryFailedOnly = false) {
    warn("");
    setBusy(true);
    const snapshot = files.map((f) =>
      retryFailedOnly && f.state === "failed" && !f.error
        ? { ...f, state: "queued" as const, uploadError: undefined, percent: 0 }
        : f,
    );
    if (retryFailedOnly) {
      update(snapshot);
    }

    const pendingIndices = snapshot.flatMap((f, index) =>
      !f.error && f.state !== "uploaded" ? [index] : [],
    );
    const activeTransform: Transform | undefined =
      formats.length === 1 &&
      formats[0] === "JPEG" &&
      sizes.length === 1 &&
      sizes[0] === 300 &&
      quality === 85 &&
      resizeMode === "contain" &&
      stripMetadata
        ? undefined
        : { formats, sizes, quality, resizeMode, stripMetadata };
    const chunks: { keySlot: string; indices: number[] }[] = [];
    for (let offset = 0; offset < pendingIndices.length; offset += CHUNK_SIZE) {
      const indices = pendingIndices.slice(offset, offset + CHUNK_SIZE);
      const slot = `${retryFailedOnly ? "retry" : "chunk"}-${indices[0]}-${indices[indices.length - 1]}-${indices.length}`;
      chunks.push({ keySlot: slot, indices });
    }

    let groupId = batch || undefined;
    const batchAnchorCount = batchProgress?.batchId === batch ? batchProgress.total : 0;
    let totalReservedInGroup = Math.max(
      batchAnchorCount,
      uploadedLocalCount + uploadFailedLocalCount,
    );
    let sessionUploaded = uploadedLocalCount;
    let sessionFailed = retryFailedOnly ? 0 : uploadFailedLocalCount;
    const totalValidFiles = snapshot.filter((f) => !f.error).length;

    const flushPct = () => {
      update((items) => {
        let changed = false;
        const next = items.map((item, idx) => {
          const p = progressMap.current[idx] ?? item.percent;
          if (p !== item.percent && item.state !== "uploaded") {
            changed = true;
            return { ...item, percent: p };
          }
          return item;
        });
        return changed ? next : items;
      });
    };
    const progressTimer = window.setInterval(flushPct, 150);

    const applyChunkResult = async (
      chunkIndices: number[],
      tickets: { imageId: string; batchId: string }[],
      uploadedIds: string[],
      failedIds: string[],
      failures: { index: number; imageId: string; message: string }[],
    ) => {
      groupId = tickets[0].batchId;
      sessionStorage.setItem("last-batch", groupId);
      setBatch(groupId);
      onBatchChange?.(groupId);

      const uploadedSet = new Set(uploadedIds);
      const failureById = new Map(failures.map((f) => [f.imageId, f.message]));
      const chunkMap = new Map<number, string>();
      chunkIndices.forEach((origIdx, n) => {
        if (tickets[n]) chunkMap.set(origIdx, tickets[n].imageId);
      });

      sessionUploaded = 0;
      sessionFailed = 0;
      update((items) => {
        const next = items.map((f, i) => {
          const ticketId = chunkMap.get(i);
          if (!ticketId) {
            if (f.state === "uploaded" && f.id) sessionUploaded++;
            else if (!f.error && f.state === "failed") sessionFailed++;
            return f;
          }
          if (uploadedSet.has(ticketId)) {
            progressMap.current[i] = 100;
            sessionUploaded++;
            return {
              ...f,
              id: ticketId,
              percent: 100,
              state: "uploaded" as const,
              uploadError: undefined,
            };
          }
          progressMap.current[i] = 0;
          sessionFailed++;
          return {
            ...f,
            id: ticketId,
            percent: 0,
            state: "failed" as const,
            uploadError: failureById.get(ticketId) ?? "Upload failed",
          };
        });
        return next;
      });

      const meta: StoredBatchMeta = {
        batchId: groupId,
        selectedCount: totalValidFiles,
        s3UploadedCount: sessionUploaded,
        failedCount: sessionFailed,
      };
      writeStoredBatchMeta(meta);
      setStoredMeta(meta);

      if (client.confirm && (uploadedIds.length > 0 || failedIds.length > 0)) {
        const updatedProgress = await client.confirm(
          groupId,
          uploadedIds,
          failedIds,
        );
        onBatchProgress?.(updatedProgress);
      }
    };

    const runChunk = async (chunk: { keySlot: string; indices: number[] }) => {
      // Split into a fresh batch if retrying would exceed the 10,000 DynamoDB batch cap.
      if (
        groupId &&
        totalReservedInGroup + chunk.indices.length > MAX_BATCH_FILES
      ) {
        groupId = undefined;
        totalReservedInGroup = 0;
      }

      keys.current[chunk.keySlot] ??= crypto.randomUUID();
      const idxSet = new Set(chunk.indices);
      update((items) =>
        items.map((f, i) =>
          idxSet.has(i) ? { ...f, state: "uploading" as const, uploadError: undefined } : f,
        ),
      );

      const prepared = await mapLimit(
        chunk.indices,
        PREPARE_CONCURRENCY,
        (index) => prepare(snapshot[index].file),
      );

      let settled: TransferResult | undefined;
      try {
        const tickets = await client.transfer(
          prepared,
          keys.current[chunk.keySlot],
          groupId,
          (n, percent) => {
            progressMap.current[chunk.indices[n]] = percent;
          },
          (res) => {
            settled = res;
          },
          activeTransform,
        );
        totalReservedInGroup += chunk.indices.length;
        const finalRes: TransferResult = settled ?? {
          tickets,
          batchId: tickets[0].batchId,
          uploadedIds: tickets.map((t) => t.imageId),
          failedIds: [],
          failures: [],
        };
        await applyChunkResult(
          chunk.indices,
          finalRes.tickets,
          finalRes.uploadedIds,
          finalRes.failedIds,
          finalRes.failures,
        );
      } catch (err) {
        const partial =
          settled ??
          (err as { partial?: TransferResult } | null)?.partial;
        if (partial && partial.tickets.length > 0) {
          totalReservedInGroup += chunk.indices.length;
          await applyChunkResult(
            chunk.indices,
            partial.tickets,
            partial.uploadedIds,
            partial.failedIds,
            partial.failures,
          );
          if (partial.failures.length > 0 && chunks.length > 1) {
            return;
          }
        }
        throw err;
      }
    };

    try {
      // Serialize chunk reservations sequentially to keep Lambda concurrency <= 1
      // while S3 uploads execute up to 8 concurrent PUTs per chunk.
      for (const next of chunks) {
        await runChunk(next);
      }
      if (sessionFailed > 0) {
        warn(
          `${sessionFailed} file(s) failed during S3 upload and can be retried safely without duplicating uploaded images.`,
        );
      }
    } catch (err) {
      warn(
        live
          ? err instanceof ApiError
            ? err.message
            : err instanceof Error && err.message
              ? err.message
              : "Transfer interrupted. Check your connection and retry."
          : "Transfer interrupted. Check browser storage and retry the same selection.",
      );
    } finally {
      window.clearInterval(progressTimer);
      flushPct();
      setBusy(false);
      refresh();
      onRefreshNow?.();
      if (live) window.setTimeout(() => onRefreshNow?.(), 2000);
    }
  }

  const validEntries = useMemo(() => files.filter((f) => !f.error), [files]);
  const count = validEntries.length;
  const uploadingCount = busy
    ? validEntries.filter((f) => f.state === "uploading").length
    : 0;
  const transferPercent = count
    ? Math.round(
        validEntries.reduce(
          (sum, entry) => sum + (entry.state === "uploaded" ? 100 : entry.percent),
          0,
        ) / count,
      )
    : batch && storedMeta && storedMeta.selectedCount > 0
      ? Math.round(
          (100 * (batchProgress?.batchId === batch ? batchProgress.uploaded : storedMeta.s3UploadedCount)) /
            storedMeta.selectedCount,
        )
      : 0;
  const previewable = validEntries.slice(0, 12);

  // Strict current-batch reconciliation: never fall back to lifetime workspace totals.
  const hasBatchProgress =
    Boolean(batch) &&
    Boolean(batchProgress) &&
    batchProgress!.batchId === batch;
  const selectedCurrentBatch =
    count > 0
      ? count
      : storedMeta?.selectedCount ??
        (hasBatchProgress ? batchProgress!.total : 0);
  const uploadedCurrentBatch = hasBatchProgress
    ? Math.max(batchProgress!.uploaded, count > 0 ? uploadedLocalCount : 0)
    : count > 0
      ? uploadedLocalCount
      : storedMeta?.s3UploadedCount ?? 0;
  const acceptedCurrentBatch = hasBatchProgress
    ? batchProgress!.accepted
    : uploadedCurrentBatch;
  const queuedCurrentBatch = hasBatchProgress ? batchProgress!.queued : 0;
  const processingCurrentBatch = hasBatchProgress
    ? batchProgress!.processing
    : 0;
  const completedCurrentBatch = hasBatchProgress
    ? batchProgress!.completed
    : 0;
  const failedCurrentBatch = Math.max(
    hasBatchProgress ? batchProgress!.failed : 0,
    count > 0 ? uploadFailedLocalCount : storedMeta?.failedCount ?? 0,
  );
  const denominatorBatch = Math.max(
    selectedCurrentBatch,
    acceptedCurrentBatch,
    hasBatchProgress ? batchProgress!.total : 0,
  );
  const remainingCurrentBatch = Math.max(
    0,
    denominatorBatch - completedCurrentBatch - failedCurrentBatch,
  );

  const batchCardTotal = hasBatchProgress ? batchProgress!.total : group.length;
  const batchCardDone = hasBatchProgress
    ? batchProgress!.completed + batchProgress!.failed
    : groupDone;
  const batchCardFailed = hasBatchProgress
    ? batchProgress!.failed
    : group.filter(failed).length;

  const filteredEntries = useMemo(() => {
    const indexed = files.map((entry, idx) => ({ entry, idx }));
    if (fileFilter === "uploaded") {
      return indexed.filter((x) => x.entry.state === "uploaded");
    }
    if (fileFilter === "failed") {
      return indexed.filter((x) => Boolean(x.entry.error) || x.entry.state === "failed");
    }
    if (fileFilter === "pending") {
      return indexed.filter(
        (x) => !x.entry.error && x.entry.state !== "uploaded" && x.entry.state !== "failed",
      );
    }
    return indexed;
  }, [files, fileFilter]);
  const visibleEntries = filteredEntries.slice(0, rowLimit);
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
              ? "Private S3 upload · Maximum 16 million pixels per image · Up to 10,000 files per batch"
              : "Local demo · Files stay in this browser until you clear local uploads · Up to 10,000 files per local batch."}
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
        <div className="transform-panel">
          <div className="transform-head">
            <div>
              <strong>Output derivatives</strong>
              <span className="muted ml-2">
                {formatTransformSummary({ formats, sizes, quality, resizeMode, stripMetadata })}
              </span>
            </div>
            <div className="flex items-center gap-2 flex-wrap">
              <button
                type="button"
                className="pill-filter"
                disabled={busy}
                onClick={() => {
                  setFormats(["JPEG", "WEBP"]);
                  setSizes([150, 400, 800]);
                  setTransformOpen(true);
                }}
              >
                Multi-variant preset (150/400/800)
              </button>
              <button
                type="button"
                className="pill-filter"
                aria-expanded={transformOpen}
                onClick={() => setTransformOpen((v) => !v)}
              >
                {transformOpen ? "Hide options" : "Customize outputs"}
              </button>
            </div>
          </div>
          {transformOpen && (
            <div className="transform-grid">
              <div className="transform-group">
                <span>Formats</span>
                <div className="flex gap-2 flex-wrap">
                  {(["JPEG", "PNG", "WEBP"] as const).map((fmt) => {
                    const selected = formats.includes(fmt);
                    return (
                      <button
                        key={fmt}
                        type="button"
                        disabled={busy || (selected && formats.length === 1)}
                        className={"pill-filter" + (selected ? " active" : "")}
                        onClick={() =>
                          setFormats((prev) =>
                            prev.includes(fmt)
                              ? prev.filter((x) => x !== fmt)
                              : [...prev, fmt],
                          )
                        }
                      >
                        {fmt}
                      </button>
                    );
                  })}
                </div>
              </div>
              <div className="transform-group">
                <span>Sizes (px)</span>
                <div className="flex gap-2 flex-wrap">
                  {[150, 300, 400, 800].map((edge) => {
                    const selected = sizes.includes(edge);
                    return (
                      <button
                        key={edge}
                        type="button"
                        disabled={busy || (selected && sizes.length === 1)}
                        className={"pill-filter" + (selected ? " active" : "")}
                        onClick={() =>
                          setSizes((prev) =>
                            prev.includes(edge)
                              ? prev.filter((x) => x !== edge)
                              : [...prev, edge].sort((a, b) => a - b),
                          )
                        }
                      >
                        {edge}px
                      </button>
                    );
                  })}
                </div>
              </div>
              <label className="transform-group">
                <span>Quality ({quality})</span>
                <input
                  type="range"
                  min={50}
                  max={100}
                  step={5}
                  disabled={busy}
                  value={quality}
                  onChange={(e) => setQuality(Number(e.target.value))}
                />
              </label>
              <label className="transform-group">
                <span>Resize mode</span>
                <select
                  aria-label="Resize mode"
                  disabled={busy}
                  value={resizeMode}
                  onChange={(e) => setResizeMode(e.target.value as "contain" | "crop")}
                >
                  <option value="contain">Contain (fit aspect ratio)</option>
                  <option value="crop">Crop (square cover)</option>
                </select>
              </label>
              <label className="transform-check">
                <input
                  type="checkbox"
                  disabled={busy}
                  checked={stripMetadata}
                  onChange={(e) => setStripMetadata(e.target.checked)}
                />
                <span>Strip EXIF metadata</span>
              </label>
              <button
                type="button"
                className="pill-filter"
                disabled={busy}
                onClick={() => {
                  setFormats(DEFAULT_TRANSFORM.formats as ("JPEG" | "PNG" | "WEBP")[]);
                  setSizes(DEFAULT_TRANSFORM.sizes ?? [300]);
                  setQuality(DEFAULT_TRANSFORM.quality ?? 85);
                  setResizeMode(DEFAULT_TRANSFORM.resizeMode ?? "contain");
                  setStripMetadata(DEFAULT_TRANSFORM.stripMetadata ?? true);
                }}
              >
                Reset default
              </button>
            </div>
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
                {files.length.toLocaleString()} selected
                {count > 0 && (busy || uploadedLocalCount > 0 || uploadFailedLocalCount > 0)
                  ? ` · ${uploadedLocalCount.toLocaleString()} of ${count.toLocaleString()} uploaded (${transferPercent}%)`
                  : ""}
              </h2>
              <button
                className="action"
                disabled={busy}
                onClick={() => {
                  update([]);
                  warn("");
                  keys.current = {};
                  progressMap.current = [];
                }}
              >
                Clear selection
              </button>
            </div>
            {count > 0 && (busy || uploadedLocalCount > 0) && (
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
                    +{(validEntries.length - previewable.length).toLocaleString()} more
                  </div>
                )}
              </div>
            )}
            {files.length > 25 && (
              <div className="file-filter-bar" role="group" aria-label="Filter selected files">
                {(
                  [
                    ["all", `All (${files.length.toLocaleString()})`],
                    ["uploaded", `Uploaded (${uploadedLocalCount.toLocaleString()})`],
                    [
                      "failed",
                      `Failed (${files.filter((f) => Boolean(f.error) || f.state === "failed").length.toLocaleString()})`,
                    ],
                    [
                      "pending",
                      `Queued (${files.filter((f) => !f.error && f.state !== "uploaded" && f.state !== "failed").length.toLocaleString()})`,
                    ],
                  ] as const
                ).map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    className={"pill-filter" + (fileFilter === key ? " active" : "")}
                    onClick={() => {
                      setFileFilter(key);
                      setRowLimit(RENDER_ROW_CAP);
                    }}
                  >
                    {label}
                  </button>
                ))}
              </div>
            )}
            <div className="file-list-scroll">
              {visibleEntries.map(({ entry, idx }) => (
                <div key={idx} className="file-row">
                  <FileImage size={20} />
                  <div className="grow min-w-0">
                    <strong className="block truncate">{entry.file.name}</strong>
                    <small>{size(entry.file.size)}</small>
                    {entry.error ? (
                      <p className="text-rose-400" role="alert">
                        {entry.error}
                      </p>
                    ) : entry.uploadError ? (
                      <p className="text-rose-400" role="alert">
                        {entry.uploadError}
                      </p>
                    ) : (
                      (busy || entry.id || entry.state === "uploaded") && (
                        <progress
                          aria-label={"Transfer " + entry.file.name}
                          max="100"
                          value={entry.percent}
                        />
                      )
                    )}
                  </div>
                  {entry.id || entry.state === "uploaded" || busy ? (
                    <span>{entry.percent}%</span>
                  ) : (
                    <button
                      aria-label={"Remove " + entry.file.name}
                      className="icon"
                      onClick={() => {
                        update(files.filter((_, n) => n !== idx));
                        keys.current = {};
                      }}
                    >
                      <Trash2 size={16} />
                    </button>
                  )}
                </div>
              ))}
              {filteredEntries.length > visibleEntries.length && (
                <button
                  type="button"
                  className="secondary mt-2"
                  onClick={() => setRowLimit((n) => n + RENDER_ROW_CAP)}
                >
                  Show {(filteredEntries.length - visibleEntries.length).toLocaleString()} more files
                </button>
              )}
            </div>
            <div className="flex gap-3 flex-wrap mt-5">
              {!sentAll && (
                <button
                  disabled={busy || count === 0 || !admitted}
                  onClick={() => void start(false)}
                  className="primary"
                >
                  <UploadCloud />
                  {busy
                    ? "Transferring…"
                    : error
                      ? "Resume upload"
                      : "Upload " + count + " image" + (count === 1 ? "" : "s")}
                </button>
              )}
              {!busy && uploadFailedLocalCount > 0 && (
                <button
                  disabled={!admitted}
                  onClick={() => void start(true)}
                  className="secondary"
                >
                  <RotateCcw size={16} />
                  Retry {uploadFailedLocalCount} failed
                </button>
              )}
            </div>
          </>
        )}
      </section>

      {visible && (
        <>
          <LivePipelineFour
            metrics={metrics}
            batchId={batch}
            selectedCount={selectedCurrentBatch}
            batchUploaded={uploadedCurrentBatch}
            uploadingCount={uploadingCount}
            acceptedCount={acceptedCurrentBatch}
            batchQueued={queuedCurrentBatch}
            batchTotal={denominatorBatch}
            transferPercent={transferPercent}
            transferBusy={busy}
            completed={completedCurrentBatch}
            failedCount={failedCurrentBatch}
            processing={processingCurrentBatch}
            remaining={remainingCurrentBatch}
            workspace={workspace}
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

      {Boolean(batch) && batchCardTotal > 0 && (
        <section className="card pad">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <h2>Batch {short(batch)}</h2>
            <a className="action" href={"#gallery/" + batch}>
              View batch <ArrowRight size={16} />
            </a>
          </div>
          <p className="mono break-all mt-3">{batch}</p>
          <p role="status" className="my-3">
            {batchCardDone} of {batchCardTotal} processed · {batchCardFailed} failed
          </p>
          <progress
            value={batchCardDone}
            max={batchCardTotal}
            aria-label="Processing progress"
          />
          <div className="file-list-scroll">
            {group.slice(0, RENDER_ROW_CAP).map((j) => (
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
