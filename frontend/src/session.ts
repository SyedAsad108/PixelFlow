import { ApiError } from "./client";

export const DAY_MS = 86_400_000;
export const REFRESH_LEAD_MS = 120_000;
export const SESSION_KEY = "pf-session";

export type StoredSession = {
  access: string;
  refresh: string;
  until: number;
  sessionUntil: number;
};

export type SessionOptions = {
  issuer: string;
  clientId: string;
  storage?: Pick<Storage, "getItem" | "setItem" | "removeItem">;
  fetcher?: typeof fetch;
  now?: () => number;
  onExpired?: () => void;
};

export function createSession(opts: SessionOptions) {
  const store = opts.storage ?? localStorage;
  const runFetch = opts.fetcher ?? fetch;
  const clock = opts.now ?? Date.now;
  let cached: StoredSession | null = null;
  let inFlight: Promise<string> | null = null;

  function read(): StoredSession | null {
    if (cached) return cached;
    try {
      const raw = store.getItem(SESSION_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw) as Partial<StoredSession>;
      if (
        typeof parsed.access !== "string" ||
        !parsed.access ||
        typeof parsed.refresh !== "string" ||
        !parsed.refresh ||
        typeof parsed.until !== "number" ||
        typeof parsed.sessionUntil !== "number"
      ) {
        store.removeItem(SESSION_KEY);
        return null;
      }
      cached = parsed as StoredSession;
      return cached;
    } catch {
      store.removeItem(SESSION_KEY);
      return null;
    }
  }

  function write(next: StoredSession) {
    cached = next;
    store.setItem(SESSION_KEY, JSON.stringify(next));
  }

  function clear() {
    cached = null;
    store.removeItem(SESSION_KEY);
  }

  function expire(): never {
    clear();
    opts.onExpired?.();
    throw new ApiError(401);
  }

  async function postToken(params: Record<string, string>) {
    let response: Response;
    try {
      response = await runFetch(opts.issuer + "/oauth2/token", {
        method: "POST",
        credentials: "omit",
        redirect: "error",
        cache: "no-store",
        signal: AbortSignal.timeout(15000),
        body: new URLSearchParams({ client_id: opts.clientId, ...params }),
      });
    } catch {
      throw new ApiError(503);
    }
    if (response.status >= 400 && response.status < 500) {
      throw new ApiError(401);
    }
    if (!response.ok) {
      throw new ApiError(503);
    }
    const payload = (await response.json()) as {
      access_token?: string;
      refresh_token?: string;
      expires_in?: number;
    };
    if (!payload.access_token || !(Number(payload.expires_in) > 0)) {
      throw new ApiError(401);
    }
    return {
      access: payload.access_token,
      refresh: payload.refresh_token,
      expiresInMs: Number(payload.expires_in) * 1000,
    };
  }

  async function exchange(
    code: string,
    verifier: string,
    redirectUri: string,
  ) {
    const token = await postToken({
      grant_type: "authorization_code",
      code,
      code_verifier: verifier,
      redirect_uri: redirectUri,
    });
    if (!token.refresh) throw new ApiError(401);
    const t = clock();
    write({
      access: token.access,
      refresh: token.refresh,
      until: t + token.expiresInMs,
      sessionUntil: t + DAY_MS,
    });
  }

  async function refresh(): Promise<string> {
    if (inFlight) return inFlight;
    const current = read();
    if (!current || clock() >= current.sessionUntil) expire();
    inFlight = (async () => {
      try {
        const renewed = await postToken({
          grant_type: "refresh_token",
          refresh_token: current.refresh,
        });
        const t = clock();
        if (t >= current.sessionUntil) expire();
        write({
          access: renewed.access,
          refresh: renewed.refresh ?? current.refresh,
          until: Math.min(t + renewed.expiresInMs, current.sessionUntil),
          sessionUntil: current.sessionUntil,
        });
        return renewed.access;
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          expire();
        }
        throw err;
      } finally {
        inFlight = null;
      }
    })();
    return inFlight;
  }

  async function token(force = false): Promise<string> {
    const current = read();
    if (!current) expire();
    const t = clock();
    if (t >= current.sessionUntil) expire();
    if (!force && t < current.until - REFRESH_LEAD_MS) {
      return current.access;
    }
    if (!force && t < current.until) {
      try {
        return await refresh();
      } catch (err) {
        if (err instanceof ApiError && err.status === 503 && clock() < current.until) {
          return current.access;
        }
        throw err;
      }
    }
    return refresh();
  }

  async function restore(): Promise<boolean> {
    const current = read();
    if (!current) return false;
    const t = clock();
    if (t >= current.sessionUntil) {
      clear();
      return false;
    }
    if (t < current.until - REFRESH_LEAD_MS) {
      return true;
    }
    try {
      await refresh();
      return true;
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        clear();
        return false;
      }
      if (clock() < current.until) return true;
      throw err;
    }
  }

  async function maintain(): Promise<boolean> {
    const current = read();
    if (!current) return false;
    const t = clock();
    if (t >= current.sessionUntil) {
      clear();
      opts.onExpired?.();
      return false;
    }
    if (t >= current.until - REFRESH_LEAD_MS) {
      try {
        await refresh();
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) return false;
        throw err;
      }
    }
    return true;
  }

  return { exchange, token, restore, maintain, clear, read };
}
