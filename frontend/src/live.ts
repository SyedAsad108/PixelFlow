import { httpClient } from "./http";
import { createSession } from "./session";

export const live = true;
const issuer =
  "https://pixelflow-dev-ae8b2ae7e6ad.auth.ap-south-1.amazoncognito.com";
const callback =
  "https://pixelflow-dev-web-ae8b2ae7e6ad.s3.ap-south-1.amazonaws.com/index.html";
const client_id = import.meta.env.VITE_POOL_CLIENT;
const listeners = new Set<() => void>();
const session = createSession({
  issuer,
  clientId: client_id,
  onExpired: () => listeners.forEach((fn) => fn()),
});
export function onSessionExpired(fn: () => void) {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}
const encode = (bytes: Uint8Array) =>
  btoa(String.fromCharCode(...bytes))
    .replaceAll("+", "-")
    .replaceAll("/", "_")
    .replace(/=+$/, "");
const random = () => encode(crypto.getRandomValues(new Uint8Array(32)));
export async function signIn() {
  if (location.origin !== new URL(callback).origin)
    throw Error("Invalid origin");
  const verifier = random(),
    state = random();
  const hash = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(verifier),
  );
  sessionStorage.setItem("pf-login", JSON.stringify({ verifier, state }));
  location.assign(
    issuer +
      "/oauth2/authorize?" +
      new URLSearchParams({
        client_id,
        redirect_uri: callback,
        response_type: "code",
        state,
        scope: "openid pixelflow/images pixelflow/metrics",
        code_challenge_method: "S256",
        code_challenge: encode(new Uint8Array(hash)),
      }),
  );
}
export async function authenticate() {
  const search = new URLSearchParams(location.search);
  if (!search.has("code") && !search.has("error")) {
    return session.restore();
  }
  history.replaceState({}, "", location.pathname);
  const flow = JSON.parse(sessionStorage.getItem("pf-login") ?? "null");
  sessionStorage.removeItem("pf-login");
  const code = search.get("code");
  if (!code || !flow?.state || flow.state !== search.get("state"))
    throw Error("Invalid login");
  await session.exchange(code, flow.verifier, callback);
  return true;
}
export async function ensureSession() {
  return session.maintain();
}
export function signOut() {
  session.clear();
  sessionStorage.removeItem("last-batch");
  location.assign(
    issuer +
      "/logout?" +
      new URLSearchParams({ client_id, logout_uri: callback }),
  );
}
export const client = httpClient(
  import.meta.env.VITE_API_ORIGIN,
  [
    "pixelflow-dev-originals-ae8b2ae7e6ad.s3.ap-south-1.amazonaws.com",
    "pixelflow-dev-thumbnails-ae8b2ae7e6ad.s3.ap-south-1.amazonaws.com",
  ],
  (force) => session.token(force),
);
export async function resume() {
  throw Error("Offline only");
}
export async function removeLocal() {
  throw Error("Offline only");
}
