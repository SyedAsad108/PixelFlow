import { test, expect } from "@playwright/test";

test("24-hour session persists across reload, refreshes once under concurrency, and handles errors", async ({
  page,
}) => {
  await page.route("**/*", (route) =>
    new URL(route.request().url()).hostname === "127.0.0.1"
      ? route.continue()
      : route.abort(),
  );
  await page.goto("/");

  const result = await page.evaluate(async () => {
    const load = (url: string) => import(/* @vite-ignore */ url);
    const { createSession, DAY_MS, SESSION_KEY } = await load(
      "/src/session.ts",
    );

    const storeData = new Map<string, string>();
    const storage = {
      getItem: (k: string) => storeData.get(k) ?? null,
      setItem: (k: string, v: string) => {
        storeData.set(k, v);
      },
      removeItem: (k: string) => {
        storeData.delete(k);
      },
    };

    let nowMs = 1_700_000_000_000;
    let tokenCalls = 0;
    let refreshCalls = 0;
    let mode: "ok" | "transient" | "revoked" = "ok";
    let expiredCount = 0;

    const fetcher: typeof fetch = async (_input, init) => {
      tokenCalls++;
      const body = new URLSearchParams(String(init?.body ?? ""));
      const grant = body.get("grant_type");
      if (grant === "authorization_code") {
        return new Response(
          JSON.stringify({
            access_token: "access-1",
            refresh_token: "refresh-1",
            expires_in: 3600,
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }
      refreshCalls++;
      if (mode === "transient") {
        return new Response("busy", { status: 503 });
      }
      if (mode === "revoked") {
        return new Response(JSON.stringify({ error: "invalid_grant" }), {
          status: 400,
          headers: { "content-type": "application/json" },
        });
      }
      return new Response(
        JSON.stringify({
          access_token: `access-${refreshCalls + 1}`,
          expires_in: 3600,
        }),
        { status: 200, headers: { "content-type": "application/json" } },
      );
    };

    const s1 = createSession({
      issuer: "https://auth.invalid",
      clientId: "client-1",
      storage,
      fetcher,
      now: () => nowMs,
      onExpired: () => expiredCount++,
    });

    await s1.exchange("code-1", "verifier-1", "https://app.invalid/index.html");
    const callsAfterLogin = tokenCalls;

    // Simulate a page refresh 10 minutes later (new session instance reading storage).
    nowMs += 10 * 60_000;
    const s2 = createSession({
      issuer: "https://auth.invalid",
      clientId: "client-1",
      storage,
      fetcher,
      now: () => nowMs,
      onExpired: () => expiredCount++,
    });
    const restoredFresh = await s2.restore();
    const callsAfterFreshRestore = tokenCalls;

    // Advance 59 minutes (inside last 2 minutes of 1h access token) and invoke 5 concurrent token() calls.
    nowMs += 49 * 60_000;
    const tokens = await Promise.all(Array.from({ length: 5 }, () => s2.token()));
    const refreshesAfterConcurrent = refreshCalls;

    // Simulate reload at 23 hours with expired access token; must refresh cleanly and stay signed in.
    nowMs += 22 * 3600_000;
    const s3 = createSession({
      issuer: "https://auth.invalid",
      clientId: "client-1",
      storage,
      fetcher,
      now: () => nowMs,
      onExpired: () => expiredCount++,
    });
    const restoredAt23h = await s3.restore();
    const tokenAt23h = await s3.token();

    // Transient 503 during refresh must NOT clear stored session when access token is still valid.
    mode = "transient";
    nowMs += 59 * 60_000;
    const keptOnTransient = await s3.token();
    const storedAfterTransient = storeData.has(SESSION_KEY);

    // Genuine 400 invalid_grant must clear session and trigger onExpired.
    mode = "revoked";
    nowMs += 2 * 60_000;
    let revokedStatus = 0;
    try {
      await s3.token();
    } catch (err) {
      revokedStatus = (err as { status: number }).status;
    }
    const storedAfterRevoked = storeData.has(SESSION_KEY);

    // Re-login and verify 24h ceiling clears session automatically at +86,400,000 ms.
    mode = "ok";
    await s3.exchange("code-2", "verifier-2", "https://app.invalid/index.html");
    nowMs += DAY_MS;
    const restoredPast24h = await s3.restore();

    return {
      callsAfterLogin,
      callsAfterFreshRestore,
      restoredFresh,
      tokens,
      refreshesAfterConcurrent,
      restoredAt23h,
      tokenAt23h,
      keptOnTransient,
      storedAfterTransient,
      revokedStatus,
      storedAfterRevoked,
      expiredCount,
      restoredPast24h,
    };
  });

  expect(result.callsAfterLogin).toBe(1);
  expect(result.callsAfterFreshRestore).toBe(1);
  expect(result.restoredFresh).toBe(true);
  expect(result.tokens).toEqual(Array(5).fill("access-2"));
  expect(result.refreshesAfterConcurrent).toBe(1);
  expect(result.restoredAt23h).toBe(true);
  expect(result.tokenAt23h).toBe("access-3");
  expect(result.keptOnTransient).toBe("access-3");
  expect(result.storedAfterTransient).toBe(true);
  expect(result.revokedStatus).toBe(401);
  expect(result.storedAfterRevoked).toBe(false);
  expect(result.expiredCount).toBe(1);
  expect(result.restoredPast24h).toBe(false);
});
