import { httpClient } from "./http";
import { ApiError } from "./client";

export const live = true;
const issuer =
  "https://pixelflow-dev-ae8b2ae7e6ad.auth.ap-south-1.amazoncognito.com";
const callback =
  "https://pixelflow-dev-web-ae8b2ae7e6ad.s3.ap-south-1.amazonaws.com/index.html";
const client_id = import.meta.env.VITE_POOL_CLIENT;
let access = "";
let until = 0;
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
  if (!search.has("code") && !search.has("error")) return false;
  history.replaceState({}, "", location.pathname);
  const flow = JSON.parse(sessionStorage.getItem("pf-login") ?? "null");
  sessionStorage.removeItem("pf-login");
  const code = search.get("code");
  if (!code || !flow?.state || flow.state !== search.get("state"))
    throw Error("Invalid login");
  const response = await fetch(issuer + "/oauth2/token", {
    method: "POST",
    credentials: "omit",
    redirect: "error",
    cache: "no-store",
    body: new URLSearchParams({
      client_id,
      grant_type: "authorization_code",
      code,
      code_verifier: flow.verifier,
      redirect_uri: callback,
    }),
  });
  if (!response.ok) throw Error("Login failed");
  const token = await response.json();
  if (!token.access_token || !(token.expires_in > 0))
    throw Error("Missing token");
  access = token.access_token;
  until = Date.now() + token.expires_in * 1000;
  return true;
}
export function signOut() {
  access = "";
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
  async () => {
    if (!access || Date.now() >= until) throw new ApiError(401);
    return access;
  },
);
export async function resume() {
  throw Error("Offline only");
}
export async function removeLocal() {
  throw Error("Offline only");
}
