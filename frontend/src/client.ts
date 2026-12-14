import type {
  Batch,
  Descriptor,
  Health,
  ImageJob,
  Metrics,
  Page,
  Ticket,
  Transform,
  TransferResult,
} from "./types";
export type Transfer = (index: number, percent: number) => void;
export type Prepared = { file: File; info: Descriptor };
export interface Client {
  list(failures: boolean, cursor?: string): Promise<Page>;
  detail(id: string): Promise<ImageJob>;
  progress(id: string): Promise<Batch>;
  confirm?(
    id: string,
    uploadedIds: string[],
    failedIds: string[],
  ): Promise<Batch>;
  retry?(id: string): Promise<ImageJob>;
  metrics(): Promise<Metrics>;
  health(): Promise<Health>;
  media(job: ImageJob, original: boolean, variantId?: string): Promise<Blob>;
  transfer(
    files: Prepared[],
    key: string,
    batch: string | undefined,
    progress: Transfer,
    onSettled?: (result: TransferResult) => void,
    transform?: Transform,
  ): Promise<Ticket[]>;
}

export class ApiError extends Error {
  constructor(public status: number) {
    super(
      (
        {
          400: "The request was rejected due to invalid input parameters.",
          401: "Your session has expired. Sign in again.",
          403: "You don’t have access to this resource.",
          404: "This image or batch is unavailable.",
          409: "The job cannot change state right now or conflicts with an existing upload.",
          410: "This thumbnail has expired.",
          413: "The image exceeds 25 MiB.",
          429: "Upload request limited. Check for existing uploads before retrying.",
          500: "The backend encountered an unexpected error.",
          503: "Uploads or a required service are currently unavailable.",
        } as Record<number, string>
      )[status] ?? `Request failed (HTTP ${status}). Check your connection and try again.`,
    );
  }
}
export async function hash(bytes: ArrayBuffer) {
  const raw = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(raw), (x) =>
    x.toString(16).padStart(2, "0"),
  ).join("");
}
export function validate(file: File) {
  const name = file.name;
  const types: Record<string, string> = {
    jpg: "image/jpeg",
    jpeg: "image/jpeg",
    png: "image/png",
    webp: "image/webp",
  };
  if (
    !name ||
    name.startsWith(".") ||
    name.trim() !== name ||
    Array.from(name).length > 180 ||
    new TextEncoder().encode(name).length > 255 ||
    /[/:\\\p{C}]/u.test(name)
  )
    return "Choose a shorter filename without special path characters.";
  if (!file.size) return "This file is empty.";
  if (file.size > 25 * 1024 * 1024) return "File exceeds 25 MiB.";
  if (
    !name.includes(".") ||
    !file.type ||
    types[name.split(".").pop()!.toLowerCase()] !== file.type
  )
    return "Choose a JPEG, PNG or WebP with a matching extension.";
}
export async function prepare(file: File): Promise<Prepared> {
  const error = validate(file);
  if (error) throw Error(error);
  return {
    file,
    info: {
      filename: file.name,
      size: file.size,
      contentType: file.type as Descriptor["contentType"],
      sha256: await hash(await file.arrayBuffer()),
    },
  };
}

// Empty pages may have a continuation cursor, especially for GET /failures.
export async function collect(client: Client, failures = false) {
  const map = new Map<string, ImageJob>();
  const seen = new Set<string>();
  let cursor: string | undefined;
  do {
    const page = await client.list(failures, cursor);
    for (const job of page.items) map.set(job.imageId, job);
    cursor = page.nextCursor ?? undefined;
    if (cursor && (seen.has(cursor) || seen.size >= 2500))
      throw Error("Could not load all pages. Refresh to try again.");
    if (cursor) seen.add(cursor);
  } while (cursor);
  return [...map.values()];
}
