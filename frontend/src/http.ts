import { ApiError, type Client, type Prepared, type Transfer } from "./client";
import type { ImageJob, Ticket, Page, Health, Metrics, Batch, Transform } from "./types";

const PUT_CONCURRENCY = 8;
const API_CONCURRENCY = 4;
const MAX_RETRIES = 5;
const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

function retryDelay(attempt: number, header?: string | null) {
  const parsed = header ? Number(header) : NaN;
  if (Number.isFinite(parsed) && parsed > 0 && parsed <= 10) {
    return parsed * 1000;
  }
  const base = Math.min(8000, 300 * 2 ** attempt);
  return base + Math.floor(Math.random() * 150);
}

// Kept separate from the offline build. The identity host supplies a token
// callback (supporting silent refresh) and approved origins when deployed.
export function httpClient(
  origin: string,
  storageHosts: string[],
  token: (force?: boolean) => Promise<string>,
): Client {
  if (new URL(origin).origin !== origin || !origin.startsWith("https://"))
    throw Error("Invalid API origin.");
  const checked = (raw: string) => {
    const url = new URL(raw);
    if (
      url.protocol !== "https:" ||
      !storageHosts.includes(url.host) ||
      url.username ||
      url.password
    )
      throw Error("Untrusted storage location.");
    return raw;
  };
  // Respect the AWS account Lambda concurrency cap across simultaneous Gallery thumbnails & polls.
  let activeApi = 0;
  const apiQueue: (() => void)[] = [];
  const acquireApiSlot = async () => {
    if (activeApi < API_CONCURRENCY) {
      activeApi++;
      return;
    }
    await new Promise<void>((resolve) => apiQueue.push(resolve));
  };
  const releaseApiSlot = () => {
    const next = apiQueue.shift();
    if (next) next();
    else activeApi = Math.max(0, activeApi - 1);
  };
  async function api<T>(
    path: string,
    body?: unknown,
    key?: string,
  ): Promise<T> {
    let forceToken = false;
    for (let attempt = 0; attempt < MAX_RETRIES; attempt++) {
      const headers: Record<string, string> = {
        Authorization: "Bearer " + (await token(forceToken)),
      };
      forceToken = false;
      if (body !== undefined) {
        headers["Content-Type"] = "application/json";
      }
      if (key) {
        headers["Idempotency-Key"] = key;
      }
      let response: Response;
      await acquireApiSlot();
      try {
        response = await fetch(origin + path, {
          headers,
          signal: AbortSignal.timeout(15000),
          method: body ? "POST" : "GET",
          body: body ? JSON.stringify(body) : undefined,
          cache: "no-store",
          redirect: "error",
          credentials: "omit",
        });
      } catch {
        releaseApiSlot();
        if (attempt + 1 >= MAX_RETRIES) throw new ApiError(503);
        await sleep(retryDelay(attempt));
        continue;
      }
      releaseApiSlot();
      if (response.status === 401 && attempt === 0) {
        forceToken = true;
        continue;
      }
      if (
        (response.status === 429 || response.status === 503) &&
        attempt + 1 < MAX_RETRIES
      ) {
        await sleep(retryDelay(attempt, response.headers.get("retry-after")));
        continue;
      }
      if (!response.ok) throw new ApiError(response.status);
      return response.json();
    }
    throw new ApiError(503);
  }
  async function media(job: ImageJob, original: boolean, variantId?: string) {
    if (original) throw Error("No original is stored in this browser.");
    const query = variantId ? `?variant=${encodeURIComponent(variantId)}` : "";
    for (let n = 0; n < 2; n++) {
      const d = await api<{ url: string; expiresAt: string }>(
        "/images/" + encodeURIComponent(job.imageId) + "/thumbnail" + query,
      );
      if (Date.parse(d.expiresAt) <= Date.now()) continue;
      const res = await fetch(checked(d.url), {
        cache: "no-store",
        credentials: "omit",
        redirect: "error",
        referrerPolicy: "no-referrer",
        signal: AbortSignal.timeout(15000),
      });
      if (res.status === 403) continue;
      if (!res.ok) throw new ApiError(res.status);
      const ctype = res.headers.get("Content-Type")?.split(";")[0];
      if (!ctype || !["image/jpeg", "image/png", "image/webp"].includes(ctype))
        throw Error("Unexpected thumbnail format.");
      return res.blob();
    }
    throw new ApiError(410);
  }
  const detail = (id: string) =>
    api<ImageJob>("/images/" + encodeURIComponent(id));
  async function transfer(
    files: Prepared[],
    key: string,
    batch: string | undefined,
    progress: Transfer,
    onSettled?: (result: import("./types").TransferResult) => void,
    transform?: Transform,
  ) {
    const single = files.length === 1 && !batch;
    const reserve = async () =>
      single
        ? [
            await api<Ticket>(
              "/images/upload-url",
              transform ? { ...files[0].info, transform } : files[0].info,
              key,
            ),
          ]
        : (
            await api<{ items: Ticket[] }>(
              "/uploads/batch",
              {
                files: files.map((f) => f.info),
                batchId: batch,
                ...(transform ? { transform } : {}),
              },
              key,
            )
          ).items;
    let tickets = await reserve();
    if (tickets.length !== files.length)
      throw Error("Incomplete batch reservation.");
    let renewing: Promise<void> | null = null;
    const renew = () => {
      if (renewing) return renewing;
      renewing = (async () => {
        const next = await reserve();
        if (
          next.length !== tickets.length ||
          next.some((t, j) => t.imageId !== tickets[j].imageId)
        )
          throw new ApiError(409);
        tickets = next;
      })().finally(() => {
        renewing = null;
      });
      return renewing;
    };
    async function sendOne(i: number, file: File) {
      let renewed = false;
      for (let attempt = 0; attempt < MAX_RETRIES; attempt++) {
        const ticket = tickets[i];
        const put = ticket.upload;
        if (!put) {
          if (
            ticket.status === "PENDING" ||
            ticket.status === "UPLOAD_FAILED" ||
            ticket.status === "EXPIRED"
          ) {
            throw new ApiError(ticket.status === "PENDING" ? 410 : 409);
          }
          progress(i, 100);
          return;
        }
        if (
          put.contentLength !== file.size ||
          put.headers["Content-Type"] !== file.type
        )
          throw Error("Upload metadata changed.");
        let status = 403;
        if (Date.parse(put.expiresAt) > Date.now()) {
          try {
            status = await new Promise<number>((resolve, reject) => {
              const xhr = new XMLHttpRequest();
              xhr.open("PUT", checked(put.url));
              xhr.timeout = 60000;
              // Storage receives signed transfer headers only. The browser sets Content-Length.
              for (const h of [
                "Content-Type",
                "If-None-Match",
                "x-amz-checksum-sha256",
              ] as const)
                xhr.setRequestHeader(h, put.headers[h]);
              xhr.upload.onprogress = (e) =>
                progress(
                  i,
                  Math.min(99, Math.floor((100 * e.loaded) / file.size)),
                );
              xhr.onload = () => resolve(xhr.status);
              xhr.onerror = xhr.ontimeout = () => reject(new ApiError(503));
              xhr.send(file);
            });
          } catch {
            if (attempt + 1 >= MAX_RETRIES) throw new ApiError(503);
            await sleep(retryDelay(attempt));
            continue;
          }
        }
        if (status >= 200 && status < 300) {
          progress(i, 100);
          return;
        }
        if (status === 412) {
          const row = await detail(ticket.imageId);
          if (row.status !== "PENDING" || Boolean(row.uploadedAt)) {
            progress(i, 100);
            return;
          }
        }
        if (status === 403 && !renewed) {
          renewed = true;
          await renew();
          continue;
        }
        if ((status === 429 || status === 503) && attempt + 1 < MAX_RETRIES) {
          await sleep(retryDelay(attempt));
          continue;
        }
        throw new ApiError(status);
      }
      throw new ApiError(503);
    }
    let cursor = 0;
    const outcomes: (Error | null)[] = Array(files.length).fill(null);
    const workers = Array.from(
      { length: Math.min(PUT_CONCURRENCY, files.length) },
      async () => {
        while (true) {
          const i = cursor++;
          if (i >= files.length) return;
          try {
            await sendOne(i, files[i].file);
          } catch (error) {
            outcomes[i] = error instanceof Error ? error : Error(String(error));
          }
        }
      },
    );
    await Promise.all(workers);
    const uploadedIds: string[] = [];
    const failedIds: string[] = [];
    const failures: { index: number; imageId: string; message: string }[] = [];
    outcomes.forEach((err, i) => {
      const id = tickets[i].imageId;
      if (err) {
        failedIds.push(id);
        failures.push({ index: i, imageId: id, message: err.message });
      } else {
        uploadedIds.push(id);
      }
    });
    const result = {
      tickets,
      batchId: tickets[0].batchId,
      uploadedIds,
      failedIds,
      failures,
    };
    onSettled?.(result);
    if (failures.length > 0) {
      const firstErr = outcomes[failures[0].index]!;
      Object.assign(firstErr, { partial: result });
      throw firstErr;
    }
    return tickets;
  }
  return {
    list: (failed, cursor) =>
      api<Page>(
        (failed ? "/failures" : "/images") +
          "?limit=50" +
          (cursor ? "&cursor=" + encodeURIComponent(cursor) : ""),
      ),
    metrics: () => api<Metrics>("/metrics"),
    health: () => api<Health>("/health"),
    progress: (id) => api<Batch>("/batches/" + encodeURIComponent(id)),
    confirm: (id, uploadedIds, failedIds) =>
      api<Batch>(
        "/batches/" + encodeURIComponent(id),
        {
          uploadedIds,
          failedIds,
        },
        "confirm-" + crypto.randomUUID(),
      ),
    retry: (id) =>
      api<ImageJob>("/failures/" + encodeURIComponent(id) + "/retry", {}),
    detail,
    media,
    transfer,
  };
}
