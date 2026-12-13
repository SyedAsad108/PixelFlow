import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwind from "@tailwindcss/vite";
import { readFileSync } from "node:fs";

// Embed reviewed results at build time. Never publish the workspace or AWS artifacts.
const summary = JSON.parse(
  readFileSync(
    new URL("../docs/evidence/phase-7/summary.json", import.meta.url),
    "utf8",
  ),
);
export default defineConfig({
  plugins: [react(), tailwind()],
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
});
