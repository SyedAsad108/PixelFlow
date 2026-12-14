# PixelFlow · 5-Minute Live Demonstration Walkthrough

**Live URL:** `https://pixelflow-dev-web-ae8b2ae7e6ad.s3.ap-south-1.amazonaws.com/index.html`  
**Region:** `ap-south-1` (Mumbai) · **Account:** `184375956977`

---

## Minute 0–1 · Architecture & Cloud State Check (Terminal)

Show the deployed ECS service, active 25 MiB revision (`revision 4`), SQS/DLQ isolation, and CloudWatch alarms using read-only AWS CLI commands:

```powershell
$env:AWS_PROFILE = "pixelflow-temporary"
$env:AWS_REGION  = "ap-south-1"

aws ecs describe-services --cluster pixelflow-dev --services pixelflow-dev-worker `
  --query "services[0].{status:status,desired:desiredCount,running:runningCount,taskDef:taskDefinition}"
aws ecs describe-task-definition --task-definition pixelflow-dev-worker `
  --query "taskDefinition.containerDefinitions[0].{image:image,env:environment[?name=='MAX_IMAGE_BYTES'||name=='MAX_IMAGE_PIXELS']}"
aws sqs get-queue-attributes --queue-url "https://sqs.ap-south-1.amazonaws.com/184375956977/pixelflow-dev-jobs" `
  --attribute-names ApproximateNumberOfMessages ApproximateNumberOfMessagesNotVisible
```

Point out:
- One running ECS task in `pixelflow-dev` with `MAX_IMAGE_BYTES=26214400` (25 MiB) and `MAX_IMAGE_PIXELS=16000000`.
- Unauthenticated `GET https://y1hwd4ez7i.execute-api.ap-south-1.amazonaws.com/health` returns `401 Unauthorized`.

---

## Minute 1–2 · Cognito Login & Session Persistence (Chrome)

1. Open `https://pixelflow-dev-web-ae8b2ae7e6ad.s3.ap-south-1.amazonaws.com/index.html`.
2. Click **Sign in with Cognito** and sign in with the demonstration user via Hosted UI PKCE.
3. On **Overview**, note workspace KPIs (`Total images`, `Completed`, `Success rate`, `Failed`) and live AWS pipeline status (`Active workers`, `Queue depth`, `Dead-letter queue`).
4. Press **F5 / Refresh** in the browser—confirm the user stays authenticated (`pf-session` auto-refreshes tokens across the 24-hour session).

---

## Minute 2–4 · Batch Upload, Live Queue & Processing Separation

1. Open **Upload images** (`#upload`). Confirm the **LIVE** telemetry indicator updates automatically every 4s.
2. Observe that **Current batch metrics** starts at `0` (`Selected: 0`, `Completed: 0`), cleanly separated from **Overall workspace** historical totals below it.
3. Select a mixed or multi-image batch (e.g., 25–100+ JPEGs, optionally including 1 corrupt `.jpg` to show DLQ protection) and click **Upload**.
4. Watch stages `1 -> 2 -> 3 -> 4` update live without page reloads:
   - `1. Upload` increments **Uploaded to S3 / Selected** strictly as presigned PUTs succeed and `POST /batches/{batchId}` commits `uploadedAt`.
   - `2. SQS Queue` shows live waiting / in-flight depth (`GET /metrics`).
   - `3. ECS Fargate Workers` displays desired / running counts and the CloudWatch scale-out policy (`>= 20`, `1/1 × 60s` -> `+1` for `20–99`, `+2` for `100–299`, `+4` for `300+`, `30s` cooldown).
   - `4. Results` tracks genuine `COMPLETED` DynamoDB jobs and `FAILED` / `Remaining` counts until the batch reaches 100% completion.

---

## Minute 4–5 · Gallery, Failed Jobs, Benchmarks & CI/CD

1. Open **Gallery** (`#gallery`) and click the latest completed thumbnail to show metadata (`originalWidth x originalHeight`, `thumbnailWidth x thumbnailHeight`, `processingTimeMs`) and download the 300px JPEG via a presigned `GET` URL (verify original buckets remain private).
2. Open **Failed jobs** (`#failures`) to inspect retained `FAILED` error codes (`INVALID_IMAGE` / `UPLOAD_FAILED`) without exposing stack traces.
3. Open **Monitoring** (`#monitoring`) and **Benchmarks** (`#benchmarks`) to compare `LT-03` (1 worker, 234.16 s), `LT-04` (auto 1–5, 194.41 s), and `LT-05` (5 ready, 47.93 s).
4. Highlight GitHub Actions CI/CD in the repository (`PixelFlow CI`, `Release frontend` via OIDC, `Release worker` 3-stage publish/register/deploy) with zero stored AWS access keys.
