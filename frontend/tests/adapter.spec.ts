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
