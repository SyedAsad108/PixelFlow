import { ApiError, type Client, type Prepared, type Transfer } from "./client";
import type { ImageJob, Ticket, Page, Health, Metrics, Batch } from "./types";

// Kept separate from the offline build. The identity host supplies an in-memory
// access token and approved origins when a deployed environment is integrated.
export function httpClient(
  origin: string,
  storageHosts: string[],
  token: () => Promise<string>,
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
  async function api<T>(
    path: string,
    body?: unknown,
    key?: string,
  ): Promise<T> {
    const headers: Record<string, string> = {
      Authorization: "Bearer " + (await token()),
    };
    if (key) {
      headers["Content-Type"] = "application/json";
      headers["Idempotency-Key"] = key;
    }
    const response = await fetch(origin + path, {
      headers,
      signal: AbortSignal.timeout(15000),
      method: body ? "POST" : "GET",
      body: body ? JSON.stringify(body) : undefined,
      cache: "no-store",
      redirect: "error",
      credentials: "omit",
    });
    if (!response.ok) throw new ApiError(response.status);
    return response.json();
  }
  async function media(job: ImageJob, original: boolean) {
    if (original) throw Error("No original is stored in this browser.");
    for (let n = 0; n < 2; n++) {
      const d = await api<{ url: string; expiresAt: string }>(
        "/images/" + encodeURIComponent(job.imageId) + "/thumbnail",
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
      if (res.headers.get("Content-Type")?.split(";")[0] !== "image/jpeg")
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
  ) {
    const single = files.length === 1 && !batch;
    const reserve = async () =>
      single
        ? [await api<Ticket>("/images/upload-url", files[0].info, key)]
        : (
            await api<{ items: Ticket[] }>(
              "/uploads/batch",
              { files: files.map((f) => f.info), batchId: batch },
              key,
            )
          ).items;
    let tickets = await reserve();
    if (tickets.length !== files.length)
      throw Error("Incomplete batch reservation.");
    for (const [i, { file }] of files.entries()) {
      for (let n = 0; n < 2; n++) {
        const ticket = tickets[i];
        const put = ticket.upload;
        if (!put) {
          if (ticket.status === "PENDING") throw new ApiError(410);
          progress(i, 100);
          break;
        }
        if (
          put.contentLength !== file.size ||
          put.headers["Content-Type"] !== file.type
        )
          throw Error("Upload metadata changed.");
        let status = 403;
        if (Date.parse(put.expiresAt) > Date.now())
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
        if (status >= 200 && status < 300) {
          progress(i, 100);
          break;
        }
        if (
          status === 412 &&
          (await detail(ticket.imageId)).status !== "PENDING"
        ) {
          progress(i, 100);
          break;
        }
        if (n || status !== 403) throw new ApiError(status);
        const renewed = await reserve();
        if (
          renewed.length !== tickets.length ||
          renewed.some((t, j) => t.imageId !== tickets[j].imageId)
        )
          throw new ApiError(409);
        tickets = renewed;
      }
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
    detail,
    media,
    transfer,
  };
}
