import type { components } from "./schema";
type Model = components["schemas"];
export type Job = Model["Job"];
export type State = Job["status"];
export type Metrics = Model["Metrics"];
export type Series = Metrics["series"][string];
export type Ticket = Model["Ticket"];
export type Descriptor = Model["File"];
export type Transform = Model["Transform"];
export type Variant = Model["Variant"];
export type Page = Model["Page"];
export type Batch = Model["Progress"];
export type WorkspaceSummary = Model["WorkspaceSummary"];
export interface TransferResult {
  tickets: Ticket[];
  batchId: string;
  uploadedIds: string[];
  failedIds: string[];
  failures: { index: number; imageId: string; message: string }[];
}
export function emptyWorkspaceSummary(): WorkspaceSummary {
  return {
    total: 0,
    uploaded: 0,
    awaitingUpload: 0,
    queued: 0,
    processing: 0,
    completed: 0,
    failed: 0,
    remaining: 0,
  };
}
export function emptyBatch(batchId = "", total = 0): Batch {
  return {
    batchId,
    total,
    accepted: 0,
    uploaded: 0,
    awaitingUpload: total,
    queued: 0,
    processing: 0,
    completed: 0,
    failed: 0,
    remaining: total,
    notIndexed: 0,
    completionPercent: 0,
    counts: {
      PENDING: 0,
      PROCESSING: 0,
      RETRYING: 0,
      COMPLETED: 0,
      FAILED: 0,
      EXPIRED: 0,
      UPLOAD_FAILED: 0,
    },
  };
}
export type Health = Model["Health"];
export type ScalingEvent = Metrics["scalingEvents"][number];
export type LiveSample = {
  at: string;
  waiting: number;
  inFlight: number;
  running: number;
  desired: number;
  pending: number;
};
export type Extra = {
  worker?: string;
  dlq?: string;
  sample?: string;
};
export type ImageJob = Job & Extra;
export const DEFAULT_TRANSFORM: Transform = {
  formats: ["JPEG"],
  sizes: [300],
  quality: 85,
  resizeMode: "contain",
  stripMetadata: true,
};
export function formatTransformSummary(t?: Transform): string {
  if (!t) return "JPEG · 300px · Q85 · Contain";
  const fmts = (t.formats ?? ["JPEG"]).join("/");
  const sizes = (t.sizes ?? [300]).map((s) => `${s}px`).join("/");
  const mode = t.resizeMode === "crop" ? "Crop" : "Contain";
  return `${fmts} · ${sizes} · Q${t.quality ?? 85} · ${mode}`;
}
export const failed = (j: Job) =>
  j.status === "FAILED" ||
  j.status === "UPLOAD_FAILED" ||
  j.status === "EXPIRED";
export const active = (j: Job) => j.status !== "COMPLETED" && !failed(j);
export const stamp = (at?: string) =>
  at
    ? new Date(at).toLocaleString("en-GB", {
        day: "numeric",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
      })
    : "—";
export const time = (at: string) =>
  new Date(at).toLocaleTimeString("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
  });
export const short = (id: string) => id.slice(0, 8);
export const size = (n?: number) =>
  n === undefined
    ? "—"
    : n < 1024
      ? n + " B"
      : n < 1048576
        ? (n / 1024).toFixed(1) + " KB"
        : (n / 1048576).toFixed(2) + " MB";
export const dimensions = (w?: number, h?: number) =>
  w && h ? w + " × " + h : "—";
export const statusLabel: Record<State, string> = {
  PENDING: "Pending",
  PROCESSING: "Processing",
  FAILED: "Failed",
  COMPLETED: "Completed",
  EXPIRED: "Expired",
  UPLOAD_FAILED: "Upload failed",
  RETRYING: "Retrying",
};
export const errText = (code?: string) =>
  (
    ({
      INVALID_IMAGE:
        "Image data is incomplete or damaged. Export a new copy and try again.",
      ANIMATED_IMAGE: "Only still images are supported. Export a single frame.",
      UNSUPPORTED_FORMAT: "Export the image as a JPEG, PNG or WebP.",
      PIXEL_LIMIT:
        "The image exceeds 16 million pixels. Resize it before uploading.",
      BYTE_LIMIT: "The image exceeds the 25 MiB upload limit.",
      RECEIVE_LIMIT: "Processing reached the delivery attempt limit.",
      INVALID_TRANSFORM: "Invalid transform configuration.",
    }) as Record<string, string>
  )[code ?? ""] ??
  "Processing could not finish. Check the file and try a new upload.";
