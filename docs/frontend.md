# Phase 8B · PixelFlow dashboard

**13 December 2026 · Local browser demonstration**  
[Source](../frontend/) · [OpenAPI contract](../backend/openapi.yaml) · [Reproduction log](evidence/phase-8b-local.txt) · [Release checklist](remediation-plan.md)

![PixelFlow overview with local photo samples and simulated pipeline metrics](evidence/phase-8b-overview.png)

## Run locally

From the PixelFlow repository, use Node.js 24 and npm. The recorded environment used Node 24.16.0 and npm 11.13.0.

```powershell
Set-Location -LiteralPath .\frontend
npm.cmd ci
npm.cmd run dev -- --port 5173 --strictPort
```

Open [PixelFlow on localhost](http://127.0.0.1:5173/). The server binds to loopback. Keep the same host and port to see the same browser data. Stop the foreground dev server with Ctrl+C. No AWS profile, Python worker, cloud token or Terraform command is required.

The build reads the archived Phase 7 summary from the repository. Keep the frontend, backend contract and docs directories together. Only the selected benchmark fields are embedded. Vite serves the frontend directory. No AWS client or cloud endpoint is included in the demo.

## Six-page walkthrough

| Page | Try it | Interpret the result |
| --- | --- | --- |
| Overview | Change the processing chart window. Focus the plot and press the left or right arrow. Open a batch. | Image totals include 12 local sample jobs, two simulated failures and your browser jobs. Success rate divides completed jobs by terminal jobs. Trends, queue and worker readings are illustrative. |
| [Upload images](evidence/phase-8b-upload-mobile.png) | Drop JPEG, PNG or WebP files, or choose files from the device. Start the batch and reload after transfer. | File progress tracks local reading and persistence. The batch tracks processing separately. Completed transfers can resume processing after reload. Unsubmitted selections cannot be restored. |
| [Gallery and details](evidence/phase-8b-details.png) | Filter by batch, status or filename. Open an image, compare dimensions and sizes, download its JPEG and press Escape. | A 900 × 600 sample gives a 300 × 200 thumbnail. Browser uploads use a 300-pixel maximum side without upscaling. Small inputs can produce a larger JPEG. |
| [Monitoring](evidence/phase-8b-monitoring.png) | Select Local demo, then change the monitoring scenario. Try the ten-minute delay, access denied and paused uploads. | This reproduces UI states. It does not change ECS, CloudWatch or an IAM policy. The simulated time series represent a separate example workload. |
| Failed jobs | Open a damaged file and inspect its error category, IDs, attempts, timestamp, worker and DLQ field. | The two sample rows illustrate redrive. Browser failures have one local attempt and no queue. |
| [Benchmarks](evidence/phase-8b-benchmarks.png) | Compare LT-03, LT-04 and LT-05, then inspect LT-08. | These are measured [Phase 7 results](benchmark-results.md). Individual modes have one trial each. This page cannot start a new workload. |

[Phone layout](evidence/phase-8b-mobile.png) · [Browser upload](evidence/phase-8b-upload-mobile.png)

## Data boundaries

- [Local adapter](../frontend/src/demo.ts) stores originals, thumbnails and jobs in the dedicated IndexedDB database pixelflow-local-v1. Closing the tab leaves them on the device. On shared devices use non-sensitive samples and select **Demo settings → Clear local uploads → Confirm removal** when finished. This clears the demo database for that origin, including other tabs. Bundled samples stay available. Demo scenario selections reset on reload.
- [Validation](../frontend/src/client.ts) checks the filename, matching media type and 25 MiB maximum. [Header checks](../frontend/src/header.ts) screen dimensions before decoding, including a 16-million-pixel limit. Browser decoding and canvas conversion are separate from Pillow. Do not use browser results as AWS benchmarks or treat client validation as a security boundary.
- The upload workspace accepts up to 1,000 files per batch selection (unlimited batches per day in `dev`/`demo`). It reserves chunks of up to 25 sequentially per batch, hashes file bytes, uploads up to four S3 objects concurrently with exponential backoff retries on `429`/`503`, and processes up to three local jobs at a time in offline demo mode. Use a current Chromium browser with IndexedDB, Web Locks and Web Crypto.
- The [sample photo credits](../frontend/public/samples/CREDITS.txt) list the original sources under the [Unsplash license](https://unsplash.com/license). Bundled JPEG previews and their dimensions and conversion measurements were generated locally with the existing worker image processor. Sample identifiers, event times and worker labels are fixtures. The browser does not contact a photo provider.
- [HTTP adapter](../frontend/src/http.ts) and [session manager](../frontend/src/session.ts) use [generated contract types](../frontend/src/schema.d.ts), HTTPS origin checks, silent Cognito `refresh_token` renewal across page refreshes (capped at 24 hours), `401` single-retry refresh, and signed storage headers. Browser tests intercept reserved .invalid hosts. Successful interception proves the request structure, session refresh, and retry behavior only. No cloud authorization, CORS, URL enforcement or AWS upload is claimed without live testing.

## Verify after changes

From frontend, with Chrome installed, run the following. The test runner starts its own Vite process if needed or reuses the existing local server on port 5173. The clean snapshot used a separate test server on port 5187. A non-Chrome test environment can use an installed Playwright browser channel through PIXELFLOW_BROWSER.

```powershell
npm.cmd run types
npm.cmd run check
npm.cmd run build
npm.cmd test
```

The types command regenerates src/schema.d.ts from the Phase 8A OpenAPI file. Review contract differences before accepting them. The [browser journeys](../frontend/tests/ui.spec.ts) include a 375-pixel viewport, representative local files, invalid inputs, reload, clearing local data, keyboard interaction and automated axe checks for the six views. The [HTTP tests](../frontend/tests/adapter.spec.ts) verify signed PUT bodies, credential separation, identical retry keys, URL refresh, access denial, host restrictions and continuation through empty pages. Automated checks cover only the tested states and Chrome environment.

## Remaining work

Phase 8C must address identity, API and operator role boundaries, the owner index, CORS, controlled configuration, managed reconciliation, alarm delivery and health. Add the authenticated frontend composition before live use. Retrieve original previews from an authorized source or retain local selections. The current API deliberately omits worker IDs and detailed redrive state. Any additional fields need an explicit authorization decision. Validate pagination, stale state, expired links and actual object enforcement against approved infrastructure before LT-10.

No part of this local phase authorizes a deployment, Terraform apply, state migration or large load.
