import { createStore, clear, get, keys, set, setMany } from "idb-keyval";
import { hash, type Client, type Prepared, type Transfer } from "./client";
import {
  active,
  failed,
  type ImageJob,
  type Metrics,
  type State,
  type Transform,
  type Variant,
} from "./types";
import samples from "./samples.json";
import { inspectHeader } from "./header";
const db = createStore("pixelflow-local-v1", "images");
const key = (id: string) => "job:" + id;
const now = () => new Date().toISOString();
const labels = {
  alpine: "alpine-lake",
  coast: "sunrise-beach",
  dunes: "monument-valley",
  forest: "forest-trail",
  city: "neon-street",
  bloom: "spring-tulips",
  waves: "ocean-swell",
  summit: "summit-view",
  palms: "surf-break",
  lake: "wildlife",
  sunset: "valley-mist",
  canyon: "golden-hour",
};
const stamp = Date.now();
const fixtures: ImageJob[] = Object.entries(labels).map(([slug, name], i) => {
  const t = stamp - (i + 1) * 72000;
  const at = new Date(t).toISOString();
  return {
    ...samples[slug as keyof typeof samples],
    filename: name + ".jpg",
    status: "COMPLETED",
    sample: slug,
    batchId:
      i < 5
        ? "cf7b03a19f7244198bc270012459b0c7"
        : "931cf0a7ef914a6a82a323db17b9c5ad",
    attempts: 1,
    worker: "demo-worker-" + ((i % 3) + 1),
    createdAt: at,
    uploadedAt: at,
    completedAt: new Date(t + 1300).toISOString(),
  };
});
for (const [i, item] of [
  {
    name: "damaged-scan.jpg",
    code: "INVALID_IMAGE",
    ftype: "PERMANENT" as const,
    dlq: "Simulated redrive (permanent validation failure)",
  },
  {
    name: "transient-timeout-upload.jpg",
    code: "S3Timeout",
    ftype: "OPERATIONAL" as const,
    dlq: "Archived in S3 DLQ archive (operational fault)",
  },
].entries()) {
  const at = new Date(stamp - (i + 1) * 1800000).toISOString();
  fixtures.push({
    imageId: (i ? "2a7c" : "19f3").repeat(16),
    batchId: "bae451cf7880457287afadaf99780ca1",
    filename: item.name,
    createdAt: at,
    uploadedAt: at,
    failedAt: at,
    worker: "demo-worker-2",
    status: "FAILED",
    attempts: 3,
    errorCode: item.code,
    failureType: item.ftype,
    manualRetryCount: 0,
    dlq: item.dlq,
  });
}
async function jobs() {
  const ids = (await keys<string>(db)).filter((id) => id.startsWith("job:"));
  const saved = (await Promise.all(ids.map((id) => get<ImageJob>(id, db)))).filter(
    (x): x is ImageJob => !!x,
  );
  const seen = new Set(saved.map((x) => x.imageId));
  return [...saved, ...fixtures.filter((f) => !seen.has(f.imageId))].sort(
    (a, b) => b.createdAt.localeCompare(a.createdAt),
  );
}
export async function removeLocal() {
  await navigator.locks.request("pixelflow-local", () => clear(db));
}
const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));
async function transfer(
  files: Prepared[],
  requestId: string,
  batch: string | undefined,
  report: Transfer,
  _onSettled?: (result: import("./types").TransferResult) => void,
  transform?: Transform,
) {
  const group = batch ?? requestId.replaceAll("-", "");
  const tickets = [];
  for (const [i, { file }] of files.entries()) {
    const imageId = await hash(
      new TextEncoder().encode("uploads/" + group + "/" + requestId + "/" + i)
        .buffer,
    );
    const existing = await get<ImageJob>(key(imageId), db);
    const row: ImageJob = existing ?? {
      imageId,
      batchId: group,
      filename: file.name,
      originalSize: file.size,
      status: "PENDING",
      attempts: 0,
      createdAt: now(),
      uploadedAt: now(),
      ...(transform ? { transform } : {}),
    };
    if (!existing) {
      // The local transfer is a browser write. Step through the source to show read progress.
      const stream = file.stream().getReader();
      let n = 0;
      while (true) {
        const { done, value } = await stream.read();
        if (done) break;
        n += value.length;
        report(i, Math.round((95 * n) / file.size));
      }
      await setMany(
        [
          [key(imageId), row],
          ["source:" + imageId, file],
        ],
        db,
      );
    }
    report(i, 100);
    tickets.push({ imageId, batchId: group, status: row.status, upload: null });
  }
  return tickets;
}
async function convert(job: ImageJob) {
  const file = await get<File>("source:" + job.imageId, db);
  if (!file) throw Error("INVALID_IMAGE");
  // Use the browser decoder only for user-selected local files.
  await inspectHeader(file);
  const bitmap = await createImageBitmap(file).catch(() => {
    throw Error("INVALID_IMAGE");
  });
  try {
    const { width, height } = bitmap;
    if (width * height > 16000000) throw Error("PIXEL_LIMIT");
    const spec = job.transform;
    const formats = spec?.formats?.length ? spec.formats : (["JPEG"] as const);
    const sizes = spec?.sizes?.length ? spec.sizes : [300];
    const quality = (spec?.quality ?? 85) / 100;
    const crop = spec?.resizeMode === "crop";
    const mimeMap = {
      JPEG: "image/jpeg",
      PNG: "image/png",
      WEBP: "image/webp",
    } as const;
    const variantBlobs: [string, Blob][] = [];
    const variants: Record<string, Variant> = {};
    let primaryBlob: Blob | undefined;
    let primaryMeta: Variant | undefined;

    for (const edge of sizes) {
      for (const fmt of formats) {
        const w = crop
          ? edge
          : Math.max(1, Math.round(width * Math.min(1, edge / Math.max(width, height))));
        const h = crop
          ? edge
          : Math.max(1, Math.round(height * Math.min(1, edge / Math.max(width, height))));
        const canvas = document.createElement("canvas");
        canvas.width = w;
        canvas.height = h;
        const ctx = canvas.getContext("2d")!;
        if (fmt === "JPEG") {
          ctx.fillStyle = "white";
          ctx.fillRect(0, 0, w, h);
        }
        ctx.imageSmoothingQuality = "high";
        if (crop) {
          const side = Math.min(width, height);
          const sx = Math.floor((width - side) / 2);
          const sy = Math.floor((height - side) / 2);
          ctx.drawImage(bitmap, sx, sy, side, side, 0, 0, w, h);
        } else {
          ctx.drawImage(bitmap, 0, 0, w, h);
        }
        const mime = mimeMap[fmt];
        const blob = await new Promise<Blob>((resolve, reject) =>
          canvas.toBlob(
            (b) => (b ? resolve(b) : reject(Error("INVALID_IMAGE"))),
            mime,
            quality,
          ),
        );
        const variantId = `${fmt.toLowerCase()}-${edge}`;
        const vMeta: Variant = {
          variantId,
          format: fmt,
          contentType: mime,
          maxEdge: edge,
          width: w,
          height: h,
          size: blob.size,
          sha256: await hash(await blob.arrayBuffer()),
        };
        variants[variantId] = vMeta;
        variantBlobs.push([`thumb:${job.imageId}:${variantId}`, blob]);
        if (!primaryBlob || (fmt === "JPEG" && edge === 300)) {
          primaryBlob = blob;
          primaryMeta = vMeta;
        }
      }
    }

    const totalOutputBytes = Object.values(variants).reduce((s, v) => s + v.size, 0);
    const chosen = primaryBlob!;
    const chosenMeta = primaryMeta!;
    return {
      blob: chosen,
      extraWrites: variantBlobs,
      metadata: {
        originalFormat: file.type.split("/")[1].toUpperCase(),
        originalWidth: width,
        originalHeight: height,
        thumbnailWidth: chosenMeta.width,
        thumbnailHeight: chosenMeta.height,
        thumbnailSize: chosenMeta.size,
        thumbnailFormat: chosenMeta.format,
        inputBytes: file.size,
        outputBytes: chosenMeta.size,
        totalOutputBytes,
        savedBytes: Math.max(0, file.size - chosenMeta.size),
        ...(spec ? { variants } : {}),
      },
    };
  } finally {
    bitmap.close();
  }
}
async function processOne(row: ImageJob) {
  const working: ImageJob = {
    ...row,
    status: "PROCESSING",
    worker: "browser-local",
    processingStartedAt: now(),
    attempts: 1,
  };
  await set(key(row.imageId), working, db);
  await sleep(650);
  const start = performance.now();
  try {
    const { blob, extraWrites, metadata } = await convert(row);
    const complete: ImageJob = {
      ...working,
      ...metadata,
      status: "COMPLETED",
      completedAt: now(),
      processingTimeMs: Math.round(performance.now() - start),
    };
    await setMany(
      [
        [key(row.imageId), complete],
        ["thumb:" + row.imageId, blob],
        ...extraWrites,
      ],
      db,
    );
  } catch (e) {
    if (
      !(e instanceof Error) ||
      !["INVALID_IMAGE", "PIXEL_LIMIT", "ANIMATED_IMAGE"].includes(e.message)
    )
      throw e;
    await set(
      key(row.imageId),
      {
        ...working,
        status: "FAILED",
        errorCode: e.message,
        failedAt: now(),
        dlq: "No queue in browser mode",
      },
      db,
    );
  }
}
let processing = false;
export async function resume(changed: () => void) {
  if (processing) return;
  processing = true;
  try {
    await navigator.locks.request("pixelflow-local", async () => {
      while (true) {
        const waiting = (await jobs()).filter(active).reverse().slice(0, 3);
        if (!waiting.length) break;
        await Promise.all(waiting.map(processOne));
        changed();
      }
    });
  } finally {
    processing = false;
  }
}
export async function media(job: ImageJob, original: boolean, variantId?: string) {
  if (job.sample) {
    const res = await fetch(
      "/" + (original ? "samples" : "previews") + "/" + job.sample + ".jpg",
    );
    if (!res.ok || !res.headers.get("Content-Type")?.startsWith("image/jpeg"))
      throw Error("Preview unavailable.");
    return res.blob();
  }
  const storageKey = original
    ? "source:" + job.imageId
    : variantId
      ? `thumb:${job.imageId}:${variantId}`
      : "thumb:" + job.imageId;
  const value = await get<Blob>(storageKey, db);
  if (!value) throw Error("Preview unavailable.");
  return value;
}
const activity = [
  3, 5, 4, 8, 13, 11, 9, 12, 18, 20, 14, 11, 13, 16, 14, 19, 25, 23, 17, 15, 16,
  13, 16, 20, 18, 21, 26, 24, 21, 23,
];
const workers = [
  1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 5, 5, 5, 5, 5, 5, 5, 5, 4, 4,
  4, 3, 3, 3,
];
function telemetry(): Metrics {
  const t = Math.floor(Date.now() / 60000) * 60000;
  const line = (values: number[]) => ({
    state: "current" as const,
    points: values.map((value, i) => ({
      value,
      at: new Date(t - (29 - i) * 60000).toISOString(),
    })),
  });
  const scale = (factor: number) => activity.map((n) => Math.round(n * factor));
  return {
    observedAt: now(),
    waiting: 18,
    inFlight: 3,
    dlqVisible: 2,
    capacity: { running: 3, desired: 3, pending: 0, min: 1, max: 5 },
    scalingEvents: [
      {
        id: "demo-scale-in-1",
        startedAt: new Date(t - 5 * 60000).toISOString(),
        endedAt: new Date(t - 4 * 60000).toISOString(),
        statusCode: "Successful",
        description: "Setting desired count to 3.",
        cause: "monitor alarm pixelflow-demo-idle in state ALARM",
      },
      {
        id: "demo-scale-out-2",
        startedAt: new Date(t - 14 * 60000).toISOString(),
        endedAt: new Date(t - 13 * 60000).toISOString(),
        statusCode: "Successful",
        description: "Setting desired count to 5.",
        cause: "monitor alarm pixelflow-demo-backlog in state ALARM",
      },
      {
        id: "demo-scale-out-1",
        startedAt: new Date(t - 24 * 60000).toISOString(),
        endedAt: new Date(t - 23 * 60000).toISOString(),
        statusCode: "Successful",
        description: "Setting desired count to 2.",
        cause: "monitor alarm pixelflow-demo-backlog in state ALARM",
      },
    ],
    series: {
      imagesPerMinute: line(activity),
      runningTasks: line(workers),
      desiredTasks: line([...workers.slice(1), 3]),
      visible: line(
        activity.map((n, i) =>
          i < 29 ? Math.round(n * (i < 17 ? 3.2 : 1.4)) : 18,
        ),
      ),
      cpuPercent: line(scale(2.7)),
      memoryPercent: line(scale(0.75)),
      oldestSeconds: line(scale(0.6)),
      processingP95Ms: line(activity.map((n) => n + 102)),
      failedAttempts: line(
        activity.map((_, i) => (i === 9 || i === 19 ? 1 : 0)),
      ),
    },
    reliability: {
      retries: 1,
      duplicateEvents: 2,
      leaseConflicts: 0,
      leaseRecoveries: 1,
      workerInterruptions: 0,
      compressionSavedBytes: 428190,
    },
    alarms: [
      {
        name: "pixelflow-demo-backlog",
        state: "OK",
        reason: "Queue visible backlog below scaling threshold.",
        updatedAt: now(),
      },
      {
        name: "pixelflow-demo-idle",
        state: "OK",
        reason: "Workers actively draining tasks.",
        updatedAt: now(),
      },
      {
        name: "pixelflow-demo-errors",
        state: "OK",
        reason: "Processing errors within SLO threshold.",
        updatedAt: now(),
      },
    ],
  };
}
export const demo: Client = {
  async list(failures, cursor) {
    const start = Number(cursor ?? 0);
    const all = await jobs();
    const rows = all.filter((j) => !failures || failed(j));
    const uploaded = all.filter(
      (j) =>
        Boolean(j.uploadedAt) ||
        j.status === "PROCESSING" ||
        j.status === "RETRYING" ||
        j.status === "COMPLETED" ||
        j.status === "FAILED",
    ).length;
    const processingCount = all.filter((j) => active(j)).length;
    const completedCount = all.filter((j) => j.status === "COMPLETED").length;
    const failedCount = all.filter((j) => failed(j)).length;
    const awaitingCount = all.filter(
      (j) => j.status === "PENDING" && !j.uploadedAt,
    ).length;
    const queuedCount = Math.max(0, all.filter((j) => j.status === "PENDING").length - awaitingCount);
    return {
      items: rows.slice(start, start + 10),
      nextCursor: rows.length > start + 10 ? String(start + 10) : null,
      ...(!failures && !cursor
        ? {
            workspace: {
              total: all.length,
              uploaded,
              awaitingUpload: awaitingCount,
              queued: queuedCount,
              processing: processingCount,
              completed: completedCount,
              failed: failedCount,
              remaining: Math.max(0, all.length - completedCount - failedCount),
            },
          }
        : {}),
    };
  },
  async detail(id) {
    const row =
      (await get<ImageJob>(key(id), db)) ??
      fixtures.find((j) => j.imageId === id);
    if (!row) throw Error("This image was removed.");
    return row;
  },
  async confirm(id, uploadedIds, failedIds) {
    const at = new Date().toISOString();
    const all = await jobs();
    for (const imageId of uploadedIds) {
      const row = all.find((j) => j.imageId === imageId && j.batchId === id);
      if (row && !row.uploadedAt) {
        row.uploadedAt = at;
        await set(key(imageId), row, db);
      }
    }
    for (const imageId of failedIds) {
      const row = all.find((j) => j.imageId === imageId && j.batchId === id);
      if (row && row.status === "PENDING" && !row.uploadedAt) {
        row.status = "UPLOAD_FAILED";
        row.failedAt = row.failedAt ?? at;
        row.errorCode = row.errorCode ?? "UPLOAD_FAILED";
        await set(key(imageId), row, db);
      }
    }
    return demo.progress(id);
  },
  async progress(id) {
    const group = (await jobs()).filter((j) => j.batchId === id);
    const counts: Record<State, number> = {
      COMPLETED: 0,
      PENDING: 0,
      PROCESSING: 0,
      FAILED: 0,
      EXPIRED: 0,
      UPLOAD_FAILED: 0,
      RETRYING: 0,
    };
    let uploaded = 0;
    let awaitingUpload = 0;
    let queued = 0;
    for (const j of group) {
      counts[j.status]++;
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
    }
    const completed = counts.COMPLETED;
    const failedTotal = counts.FAILED + counts.UPLOAD_FAILED + counts.EXPIRED;
    const processingTotal = counts.PROCESSING + counts.RETRYING;
    const terminal = completed + failedTotal;
    return {
      counts,
      total: group.length,
      accepted: group.length,
      uploaded,
      awaitingUpload,
      queued,
      processing: processingTotal,
      completed,
      failed: failedTotal,
      remaining: Math.max(0, group.length - terminal),
      batchId: id,
      notIndexed: 0,
      completionPercent: group.length
        ? Math.round((10000 * terminal) / group.length) / 100
        : 0,
    };
  },
  async metrics() {
    return telemetry();
  },
  async health() {
    return { status: "ok", admission: "open" };
  },
  async retry(id) {
    const row =
      (await get<ImageJob>(key(id), db)) ??
      fixtures.find((j) => j.imageId === id);
    if (!row || row.status !== "FAILED") {
      throw Error("Only failed jobs can be retried.");
    }
    if (row.failureType === "PERMANENT") {
      throw Error("Permanent validation failures require uploading a repaired file.");
    }
    const next: ImageJob = {
      ...row,
      status: "RETRYING",
      manualRetryCount: (row.manualRetryCount ?? 0) + 1,
      retriedAt: now(),
      errorCode: undefined,
      failedAt: undefined,
      failureType: undefined,
    };
    await set(key(id), next, db);
    return next;
  },
  transfer,
  media,
};
