import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwind from "@tailwindcss/vite";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

// Embed reviewed results at build time. Never publish the workspace or AWS artifacts.
const summary = JSON.parse(
  readFileSync(
    new URL("../docs/evidence/phase-7/summary.json", import.meta.url),
    "utf8",
  ),
);
export default defineConfig(({ mode }) => {
  const live = mode === "live";
  const api = process.env.VITE_API_ORIGIN ?? "";
  if (
    live &&
    (!/^https:\/\/[a-z0-9]+\.execute-api\.ap-south-1\.amazonaws\.com$/.test(
      api,
    ) ||
      !/^[a-z0-9]{10,40}$/.test(process.env.VITE_POOL_CLIENT ?? ""))
  )
    throw Error("Missing or invalid live API or Cognito client");
  return {
    resolve: {
      alias: live
        ? [
            {
              find: /^\.\/adapter$/,
              replacement: fileURLToPath(
                new URL("./src/live.ts", import.meta.url),
              ),
            },
          ]
        : [],
    },
    build: { copyPublicDir: !live },
    plugins: [
      react(),
      tailwind(),
      ...(live
        ? [
            {
              name: "live-site",
              transformIndexHtml(html: string) {
                const policy =
                  "default-src 'none'; base-uri 'none'; form-action 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' blob: data:; connect-src " +
                  api +
                  " https://pixelflow-dev-ae8b2ae7e6ad.auth.ap-south-1.amazoncognito.com https://pixelflow-dev-originals-ae8b2ae7e6ad.s3.ap-south-1.amazonaws.com https://pixelflow-dev-thumbnails-ae8b2ae7e6ad.s3.ap-south-1.amazonaws.com";
                return html.replace(
                  "<head>",
                  '<head><meta http-equiv="Content-Security-Policy" content="' +
                    policy +
                    '">',
                );
              },
            },
          ]
        : []),
    ],
    define: {
      __PHASE_SEVEN__: JSON.stringify(
        Object.values(summary as Record<string, Record<string, unknown>>).map(
          (run) =>
            Object.fromEntries(
              [
                "case",
                "batch",
                "mode",
                "uploads",
                "uploadFailures",
                "successful",
                "failed",
                "concurrency",
                "peakQueue",
                "peakWorkers",
                "durationSeconds",
                "imagesPerSecond",
                "estimatedMarginalUSD",
                "conversionMs",
                "endToEndMs",
              ].map((name) => [name, run[name]]),
            ),
        ),
      ),
    },
    server: { host: "127.0.0.1", fs: { strict: true } },
    preview: { host: "127.0.0.1" },
  };
});
