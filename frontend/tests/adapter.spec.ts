import { test, expect } from "@playwright/test";
import { readFileSync } from "node:fs";
import type { httpClient } from "../src/http";
import type { collect, prepare } from "../src/client";
declare global {
  interface Window {
    localClient: ReturnType<typeof httpClient>;
    prepareFile: typeof prepare;
    collectPages: typeof collect;
  }
}
const id = "a".repeat(64),
  batch = "b".repeat(32);
test.beforeEach(async ({ page }) => {
  await page.route("**/*", (route) =>
    new URL(route.request().url()).hostname === "127.0.0.1"
      ? route.continue()
      : route.abort(),
  );
  await page.goto("/");
  await page.evaluate(async () => {
    const load = (url: string) => import(/* @vite-ignore */ url);
    const { httpClient } = await load("/src/http.ts");
    const { prepare, collect } = await load("/src/client.ts");
    window.localClient = httpClient(
      "https://api.invalid",
      ["storage.invalid"],
      async () => "test-only",
    );
    window.prepareFile = prepare;
    window.collectPages = collect;
  });
});
test("direct PUT with original bytes, no API credentials, one expired ticket renewal", async ({
  page,
}) => {
  let attempts = 0;
  const keys: string[] = [];
  const requests: {
    body: string | undefined;
    auth?: string;
    condition?: string;
  }[] = [];
  await page.route("https://api.invalid/**", async (route) => {
    const request = route.request();
    keys.push(request.headers()["idempotency-key"]);
    const body = request.postDataJSON();
    expect(request.headers().authorization).toBe("Bearer test-only");
    expect(body.sha256).toEqual(
      "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
    );
    await route.fulfill({
      json: {
        imageId: id,
        batchId: batch,
        status: "PENDING",
        upload: {
          contentLength: 3,
          headers: {
            "Content-Type": "image/jpeg",
            "If-None-Match": "*",
            "x-amz-checksum-sha256": Buffer.from(body.sha256, "hex").toString(
              "base64",
            ),
          },
          url: "https://storage.invalid/put",
          expiresAt: "2100-01-01T00:00:00Z",
        },
      },
    });
  });
  await page.route("https://storage.invalid/**", async (route) => {
    const req = route.request();
    requests.push({
      auth: req.headers().authorization,
      body: req.postDataBuffer()?.toString(),
      condition: req.headers()["if-none-match"],
    });
    await route.fulfill({ status: ++attempts === 1 ? 403 : 200, body: "" });
  });
  const result = await page.evaluate(async () => {
    const photo = new File(["abc"], "test.jpg", { type: "image/jpeg" });
    const events: number[] = [];
    await window.localClient.transfer(
      [await window.prepareFile(photo)],
      "fixture-request-123",
      undefined,
      (_, pct) => events.push(pct),
    );
    return events.at(-1);
  });
  expect(result).toBe(100);
  expect(keys).toEqual(["fixture-request-123", "fixture-request-123"]);
  expect(requests).toEqual(
    Array(2).fill({ auth: undefined, body: "abc", condition: "*" }),
  );
});
test("expired thumbnail refreshes once, denied requests and untrusted origins stay blocked", async ({
  page,
}) => {
  let issued = 0,
    downloads = 0;
  await page.route("https://api.invalid/**", async (route) => {
    if (!route.request().url().endsWith("/thumbnail"))
      return route.fulfill({ status: 403, body: "" });
    await route.fulfill({
      json: {
        url:
          "https://" + (++issued > 2 ? "other" : "storage") + ".invalid/file",
        expiresAt: "2100-01-01T00:00:00Z",
      },
    });
  });
  await page.route("https://storage.invalid/**", async (route) => {
    expect(route.request().headers().authorization).toBeUndefined();
    await route.fulfill({
      status: ++downloads === 1 ? 403 : 200,
      contentType: "image/jpeg",
      body: readFileSync("public/previews/city.jpg"),
    });
  });
  const result = await page.evaluate(async (imageId) => {
    const c = window.localClient;
    const job = {
      imageId,
      batchId: "0".repeat(32),
      status: "COMPLETED" as const,
      filename: "file",
      attempts: 1,
      createdAt: "",
    };
    const file = await c.media(job, false);
    return [
      file.type,
      await c.metrics().catch((e) => e.status),
      await c.media(job, false).catch((e) => e.message),
    ];
  }, id);
  expect(result).toEqual(["image/jpeg", 403, "Untrusted storage location."]);
  expect(downloads).toBe(2);
});
test("empty failure pages continue and repeated cursors stop", async ({
  page,
}) => {
  let repeat = false;
  await page.route("https://api.invalid/**", async (route) => {
    const cursor = new URL(route.request().url()).searchParams.get("cursor");
    await route.fulfill({
      json:
        cursor && !repeat
          ? { items: [{ imageId: id }], nextCursor: null }
          : { items: [], nextCursor: "a+b=" },
    });
  });
  expect(
    await page.evaluate(
      async () => (await window.collectPages(window.localClient, true)).length,
    ),
  ).toBe(1);
  repeat = true;
  expect(
    await page.evaluate(() =>
      window.collectPages(window.localClient, true).catch((e) => e.message),
    ),
  ).toContain("Could not load all pages");
});
test("429 message avoids daily quota block and multi-batch >100 transfers succeed", async ({
  page,
}) => {
  let counter = 0;
  await page.route("https://api.invalid/**", async (route) => {
    const req = route.request();
    if (req.url().endsWith("/health")) {
      return route.fulfill({ json: { status: "ok", admission: "open" } });
    }
    const body = req.postDataJSON();
    const files = body.files as { sha256: string }[];
    const group = body.batchId ?? String(++counter).padStart(32, "0");
    await route.fulfill({
      status: 201,
      json: {
        batchId: group,
        items: files.map((f, idx) => ({
          imageId: `${group}${String(idx).padStart(32, "0")}`,
          batchId: group,
          status: "PENDING",
          upload: {
            contentLength: 3,
            headers: {
              "Content-Type": "image/jpeg",
              "If-None-Match": "*",
              "x-amz-checksum-sha256": Buffer.from(f.sha256, "hex").toString(
                "base64",
              ),
            },
            url: `https://storage.invalid/put/${group}/${idx}`,
            expiresAt: "2100-01-01T00:00:00Z",
          },
        })),
      },
    });
  });
  await page.route("https://storage.invalid/**", (route) =>
    route.fulfill({ status: 200, body: "" }),
  );
  const summary = await page.evaluate(async () => {
    const load = (url: string) => import(/* @vite-ignore */ url);
    const { ApiError } = await load("/src/client.ts");
    const msg429 = new ApiError(429).message;
    const prepared = await Promise.all(
      Array.from({ length: 25 }, async (_, i) =>
        window.prepareFile(
          new File(["abc"], `img-${i}.jpg`, { type: "image/jpeg" }),
        ),
      ),
    );
    let total = 0;
    for (let batchNum = 0; batchNum < 2; batchNum++) {
      let groupId: string | undefined;
      for (let chunk = 0; chunk < 2; chunk++) {
        const res = await window.localClient.transfer(
          prepared,
          `batch-${batchNum}-chunk-${chunk}-key`,
          groupId,
          () => undefined,
        );
        groupId = res[0].batchId;
        total += res.length;
      }
    }
    const extra = await window.localClient.transfer(
      prepared,
      "batch-2-chunk-0-key",
      undefined,
      () => undefined,
    );
    total += extra.length;
    return { msg429, total };
  });
  expect(summary.msg429).not.toMatch(/daily|midnight/i);
  expect(summary.msg429).toContain("Upload request limited");
  expect(summary.total).toBe(125);
});
test("httpClient bounds concurrent S3 PUTs, retries transient 429/503, and refreshes on 401", async ({
  page,
}) => {
  let reserveAttempts = 0;
  let activePuts = 0;
  let peakPuts = 0;
  let putFailsRemaining = 2;
  let healthCalls = 0;
  await page.route("https://api.invalid/**", async (route) => {
    const req = route.request();
    if (req.url().endsWith("/health")) {
      healthCalls++;
      if (healthCalls === 1) {
        return route.fulfill({ status: 401, json: { code: "UNAUTHORIZED" } });
      }
      expect(req.headers().authorization).toBe("Bearer refreshed-token");
      return route.fulfill({ json: { status: "ok", admission: "open" } });
    }
    reserveAttempts++;
    if (reserveAttempts === 1) {
      return route.fulfill({
        status: 429,
        headers: { "retry-after": "0.05" },
        json: { code: "RATE_LIMITED" },
      });
    }
    const files = req.postDataJSON().files as { sha256: string }[];
    await route.fulfill({
      status: 201,
      json: {
        batchId: "c".repeat(32),
        items: files.map((f, idx) => ({
          imageId: `${String(idx).padStart(64, "0")}`,
          batchId: "c".repeat(32),
          status: "PENDING",
          upload: {
            contentLength: 3,
            headers: {
              "Content-Type": "image/jpeg",
              "If-None-Match": "*",
              "x-amz-checksum-sha256": Buffer.from(f.sha256, "hex").toString(
                "base64",
              ),
            },
            url: `https://storage.invalid/put/${idx}`,
            expiresAt: "2100-01-01T00:00:00Z",
          },
        })),
      },
    });
  });
  await page.route("https://storage.invalid/**", async (route) => {
    activePuts++;
    peakPuts = Math.max(peakPuts, activePuts);
    await new Promise((r) => setTimeout(r, 40));
    activePuts--;
    if (putFailsRemaining > 0) {
      putFailsRemaining--;
      return route.fulfill({ status: 503, body: "" });
    }
    return route.fulfill({ status: 200, body: "" });
  });

  const result = await page.evaluate(async () => {
    const load = (url: string) => import(/* @vite-ignore */ url);
    const { httpClient } = await load("/src/http.ts");
    let current = "initial-token";
    const c = httpClient(
      "https://api.invalid",
      ["storage.invalid"],
      async (force?: boolean) => {
        if (force) current = "refreshed-token";
        return current;
      },
    );
    const health = await c.health();
    const prepared = await Promise.all(
      Array.from({ length: 12 }, async (_, i) =>
        window.prepareFile(
          new File(["abc"], `p-${i}.jpg`, { type: "image/jpeg" }),
        ),
      ),
    );
    const progresses = Array(12).fill(0);
    const tickets = await c.transfer(
      prepared,
      "retry-concurrent-key-1",
      undefined,
      (i: number, pct: number) => {
        progresses[i] = pct;
      },
    );
    return { health, count: tickets.length, progresses };
  });

  expect(result.health.admission).toBe("open");
  expect(result.count).toBe(12);
  expect(result.progresses).toEqual(Array(12).fill(100));
  expect(reserveAttempts).toBe(2);
  expect(peakPuts).toBeGreaterThan(1);
  expect(peakPuts).toBeLessThanOrEqual(8);
});
test("metrics polling fetches fresh AWS telemetry every poll and surfaces errors cleanly", async ({
  page,
}) => {
  let pollCount = 0;
  await page.route("https://api.invalid/metrics", async (route) => {
    pollCount++;
    if (pollCount === 2) {
      return route.fulfill({ status: 403, json: { code: "FORBIDDEN" } });
    }
    return route.fulfill({
      json: {
        observedAt: new Date(1797180000000 + pollCount * 4000).toISOString(),
        waiting: pollCount === 1 ? 120 : 45,
        inFlight: 5,
        dlqVisible: 1,
        capacity: { running: pollCount === 1 ? 2 : 5, desired: 5, pending: 0, min: 1, max: 5 },
        scalingEvents: [],
        series: {
          cpuPercent: { state: "current", points: [] },
          memoryPercent: { state: "current", points: [] },
          desiredTasks: { state: "current", points: [] },
          runningTasks: { state: "current", points: [] },
          visible: { state: "current", points: [] },
          oldestSeconds: { state: "current", points: [] },
          imagesPerMinute: { state: "missing", points: [] },
          failedAttempts: { state: "missing", points: [] },
          processingP95Ms: { state: "missing", points: [] },
        },
      },
    });
  });

  const out = await page.evaluate(async () => {
    const first = await window.localClient.metrics();
    let secondErr = 0;
    try {
      await window.localClient.metrics();
    } catch (e) {
      secondErr = (e as { status: number }).status;
    }
    const third = await window.localClient.metrics();
    return { first, secondErr, third };
  });

  expect(out.first.waiting).toBe(120);
  expect(out.first.capacity.running).toBe(2);
  expect(out.secondErr).toBe(403);
  expect(out.third.waiting).toBe(45);
  expect(out.third.capacity.running).toBe(5);
  expect(pollCount).toBe(3);
});
test("partial chunk transfer reports exact S3 uploadedIds and failedIds and confirms via POST /batches/{batchId}", async ({
  page,
}) => {
  let confirmedPayload: { uploadedIds?: string[]; failedIds?: string[] } | undefined;
  let confirmContentType = "";
  let confirmIdempKey = "";
  await page.route("https://api.invalid/**", async (route) => {
    const req = route.request();
    const url = req.url();
    if (url.endsWith("/uploads/batch")) {
      const files = req.postDataJSON().files as { sha256: string }[];
      return route.fulfill({
        status: 201,
        json: {
          batchId: "d".repeat(32),
          items: files.map((f, idx) => ({
            imageId: `${String(idx).padStart(64, "d")}`,
            batchId: "d".repeat(32),
            status: "PENDING",
            upload: {
              contentLength: 3,
              headers: {
                "Content-Type": "image/jpeg",
                "If-None-Match": "*",
                "x-amz-checksum-sha256": Buffer.from(f.sha256, "hex").toString(
                  "base64",
                ),
              },
              url: `https://storage.invalid/partial/${idx}`,
              expiresAt: "2100-01-01T00:00:00Z",
            },
          })),
        },
      });
    }
    if (url.endsWith(`/batches/${"d".repeat(32)}`) && req.method() === "POST") {
      confirmedPayload = req.postDataJSON();
      confirmContentType = req.headers()["content-type"] ?? "";
      confirmIdempKey = req.headers()["idempotency-key"] ?? "";
      return route.fulfill({
        json: {
          batchId: "d".repeat(32),
          total: 4,
          accepted: 4,
          uploaded: confirmedPayload?.uploadedIds?.length ?? 0,
          awaitingUpload: 0,
          queued: confirmedPayload?.uploadedIds?.length ?? 0,
          processing: 0,
          completed: 0,
          failed: confirmedPayload?.failedIds?.length ?? 0,
          remaining: confirmedPayload?.uploadedIds?.length ?? 0,
          notIndexed: 0,
          completionPercent: 25,
          counts: {
            PENDING: 3,
            PROCESSING: 0,
            RETRYING: 0,
            COMPLETED: 0,
            FAILED: 0,
            EXPIRED: 0,
            UPLOAD_FAILED: 1,
          },
        },
      });
    }
    return route.fulfill({ status: 404, body: "" });
  });
  await page.route("https://storage.invalid/partial/**", async (route) => {
    if (route.request().url().endsWith("/2")) {
      return route.fulfill({ status: 400, body: "bad checksum" });
    }
    return route.fulfill({ status: 200, body: "" });
  });

  const outcome = await page.evaluate(async () => {
    const prepared = await Promise.all(
      Array.from({ length: 4 }, (_, i) =>
        window.prepareFile(new File(["abc"], `p-${i}.jpg`, { type: "image/jpeg" })),
      ),
    );
    let settled:
      | { batchId: string; uploadedIds: string[]; failedIds: string[] }
      | undefined;
    let errMsg = "";
    try {
      await window.localClient.transfer(
        prepared,
        "partial-chunk-key-1",
        undefined,
        () => undefined,
        (res) => {
          settled = {
            batchId: res.batchId,
            uploadedIds: res.uploadedIds,
            failedIds: res.failedIds,
          };
        },
      );
    } catch (e) {
      errMsg = (e as Error).message;
    }
    const progress = await window.localClient.confirm!(
      settled!.batchId,
      settled!.uploadedIds,
      settled!.failedIds,
    );
    return { settled, errMsg, progress };
  });

  expect(outcome.errMsg).toBeTruthy();
  expect(outcome.settled?.uploadedIds).toHaveLength(3);
  expect(outcome.settled?.failedIds).toHaveLength(1);
  expect(confirmedPayload?.uploadedIds).toHaveLength(3);
  expect(confirmedPayload?.failedIds).toHaveLength(1);
  expect(confirmContentType).toBe("application/json");
  expect(confirmIdempKey).toMatch(/^[a-zA-Z0-9_-]{16,80}$/);
  expect(outcome.progress.uploaded).toBe(3);
  expect(outcome.progress.completed).toBe(0);
  expect(outcome.progress.failed).toBe(1);
});
test("httpClient bounds simultaneous API invocations to stay below Lambda concurrency limit", async ({
  page,
}) => {
  let activeApi = 0;
  let peakApi = 0;
  await page.route("https://api.invalid/**", async (route) => {
    activeApi++;
    peakApi = Math.max(peakApi, activeApi);
    await new Promise((r) => setTimeout(r, 40));
    activeApi--;
    await route.fulfill({ json: { status: "ok", admission: "open" } });
  });
  const count = await page.evaluate(async () => {
    const res = await Promise.all(
      Array.from({ length: 12 }, () => window.localClient.health()),
    );
    return res.length;
  });
  expect(count).toBe(12);
  expect(peakApi).toBeGreaterThan(1);
  expect(peakApi).toBeLessThanOrEqual(4);
});
