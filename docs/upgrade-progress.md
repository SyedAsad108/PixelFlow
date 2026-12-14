# PixelFlow 2.0 · Upgrade Progress & Live Verification Record

**Deployed Live Commit (`frontend` + `worker rev 6`):** `5b453fe925b60bbd15e8da03be41b378eb613289` (PR #26, `main`)  
**Synchronized IaC `main` Commit (`0` drift vs live `dev`):** `bdb30dc32a692ebe5f9efefb8c3de20a10d87c2f` (PRs #27–#31)  
**Target AWS Account / Region:** `184375956977` / `ap-south-1` (Mumbai)

---

## Verified Deployment & GitHub Actions Evidence

- **Frontend OIDC Release (`site.yml`):** Run [`49294514690`](https://github.com/SyedAsad108/PixelFlow/actions/runs/49294514690) (`5b453fe9`) — `build` + `publish` succeeded (`0` errors); live [`index.html`](https://pixelflow-dev-web-ae8b2ae7e6ad.s3.ap-south-1.amazonaws.com/index.html) SHA-256 `c7c30db3dba316c1890e25063431c1c81f9ee6a4541a5bf08284d808b08124da`, assets `index-g_sxcXaX.js` & `index-C6V3uo0t.css`; Chromium headless check confirmed `"title": "Overview · PixelFlow"`, `"bodyBg": "rgb(8, 13, 25)"`, `375px` mobile `overflow=false`, `consoleErrors=[]`.
- **Worker OIDC Release (`deploy.yml`):**
  - `publish` run [`49293916875`](https://github.com/SyedAsad108/PixelFlow/actions/runs/49293916875): pushed immutable ECR image `184375956977.dkr.ecr.ap-south-1.amazonaws.com/pixelflow-dev-worker:5b453fe925b60bbd15e8da03be41b378eb613289` (`sha256:749b853235c277f456ac33f89c1315175a3daf814652bba29baa93532841a6d5`).
  - `register` run [`49295001317`](https://github.com/SyedAsad108/PixelFlow/actions/runs/49295001317): registered `pixelflow-dev-worker:6` (`ACTIVE`).
  - `deploy` run [`49324480291`](https://github.com/SyedAsad108/PixelFlow/actions/runs/49324480291): rolled out `pixelflow-dev-worker:6` (`1/1` running, `HEALTHY`, `COMPLETED`).
- **Backend API & Observer:** `pixelflow-dev-api` (`CodeSha256: fCYyaufDJ2RnYW0lmUex+YsyAUXQfzCRc96kPYh4Ah8=`, `DAILY_UPLOAD_LIMIT=0`), 13 HTTP API v2 routes live, `pixelflow-dev-observer` EventBridge reconciler live, SNS email alert subscription (`pixelflow-dev-alerts`) confirmed.
- **Final `main` CI & Baseline Drift (`bdb30dc3`):** `PixelFlow CI` [`49367976751`](https://github.com/SyedAsad108/PixelFlow/actions/runs/49367976751) & `PixelFlow Release Pipeline` [`49367976788`](https://github.com/SyedAsad108/PixelFlow/actions/runs/49367976788) succeeded; `terraform plan -detailed-exitcode` against `dev` returned `No changes.` (`economy`, `on_demand`, `worker_mode=auto`, `enable_kms_cmk=false`, `rev 6`, `0` Interface endpoints); `python -m scripts.smoke_test --mode direct` passed in `2.922s` (`JPEG 300x225`, `5,226` bytes).

## Live AWS Experiments (`E01`–`E14`)

| Exp | Scope Verified | Key Measured Result |
| :---: | :--- | :--- |
| **`E01`** | Auth API upload → S3 → SQS → ECS → DDB → Thumbnail | `batch 2001cc4b...`, `imageId 9dd55975...`, `7.7s` E2E (`87ms` worker), `COMPLETED`, `JPEG 300x225` (`5,030` bytes, EXIF stripped) |
| **`E02`** | Multi-variant `JPEG/PNG/WEBP` × `[150, 400, 800]` crop | All `9/9` variants verified in `5.59s` E2E with exact dimensions, EXIF strip & SHA-256 checksums |
| **`E03`** | 1,000-image concurrent upload & scale-out | `1,000/1,000` `COMPLETED` (`0` failed) in `77.16s` (`12.96 img/s`), peak SQS visible `791`, ECS scaled `1 → 5`, worker `p50=19ms`, `p95=39ms` |
| **`E04`** | Automatic scale-to-zero (`auto_zero`) | ECS scaled `1 → 0` automatically in `179.0s` via `pixelflow-dev-idle` → `pixelflow-dev-queue-in` (`ecsRunning=0`) |
| **`E05`** | Automatic wake-from-zero (`auto_zero`) | Fixed CW `ECS RunningTaskCount` zero-datapoint gap (PR #28); woke `0 → 1`, processed `e05-wake.png` in `200.3s`, drained back to `0/0` in `431.1s` |
| **`E06`** | Corrupt image → retries → DLQ → Observer → SNS + manual retry | Corrupt `.jpg` failed `3` retries → DLQ → `pixelflow-dev-observer` archived S3 JSON + DDB `PERMANENT` `FAILED`; `/retry` blocked `409`; operational failure `/retry` `202` → `COMPLETED` |
| **`E07`** | Duplicate SQS delivery idempotency | Logged `duplicate_completed`; `completedAt` & `attempts` unchanged |
| **`E08`** | Task termination (`ecs.stop_task`) mid-batch recovery | Replacement worker started in `38s`; `12/12` `COMPLETED` (`0` lost) |
| **`E09`** | Partial-output crash reuse | Pre-seeded `jpeg-150.jpg` logged `variant_reused` (`1` reused, `4/4` completed) |
| **`E10`** | Broken startup revision (`sys.exit(1)`) | ECS Deployment Circuit Breaker automatically rolled back `rev 7 → rev 6` in `157.8s` |
| **`E11`** | Healthy-startup broken revision (`MAX_IMAGE_BYTES=1024`) | `release_worker.py` Rollback B caught smoke failure (`BYTE_LIMIT`) and rolled back `rev 9 → rev 6` in `441.4s` |
| **`E12`** | AuthN / AuthZ / tenant isolation | Unauth `401`; non-operator `/metrics` `403`, `/failures/{id}/retry` `403`, cross-tenant `404`; operator `200` |
| **`E13`** | `capacity_profile = "mixed_spot"` (`FARGATE` + `FARGATE_SPOT`) | Verified mixed capacity strategy + bi-directional `force_new_deployment` fix (PR #29) + both launch types healthy (`smoke_test` `3.703s`) |
| **`E14`** | `networking_profile = "isolated"` + `enable_kms_cmk = true` | Added STS interface endpoint (PR #27), endpoint ordering (PR #30), Gateway prefix-list SG egress (PR #31); task ran in private subnet w/ `publicIp=null`, CMK rotation `365d`, `smoke_test` `3.738s` |

*(Live note: During post-`E14` teardown of `enable_kms_cmk=false`, DynamoDB SSE remained bound to the deleted CMK until reverted to AWS-owned encryption via `update-table --sse-specification Enabled=false` before scheduling CMK deletion; all other resources returned to AWS-managed encryption cleanly.)*

---

## Task Tracker (`PROGRESS_PROTOCOL`)

| Task ID | Status | Implementation Summary | Key Files | Verification Result | Remaining Live / Manual Action |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `PHASE_00` | `LIVE_VERIFIED` | Baseline audit & classification (`52a2e16` → `bdb30dc3`) | `docs/upgrade-progress.md`, `docs/evaluation/rubric-mapping.md` | Baseline & live drift verified (`No changes.`) | Complete |
| `PHASE_01` | `LIVE_VERIFIED` | Cohesive single-build OIDC Dev->Prod pipeline, SBOM, Cosign, path filters + existing OIDC workflows | `.github/workflows/{ci,release-pipeline,site,deploy}.yml`, `scripts/check_image.py` | CI [`49367976751`](https://github.com/SyedAsad108/PixelFlow/actions/runs/49367976751) & Dev OIDC runs green | `production` env approval & `WORKER_RELEASE_ENABLED` repo var for auto-`release-pipeline` |
| `PHASE_02` | `LIVE_VERIFIED` | Functional end-to-end smoke verification (`direct` & `api`) + Rollback B | `scripts/smoke_test.py`, `scripts/release_worker.py` | `E10` (circuit breaker `157.8s`), `E11` (Rollback B `441.4s`), steady smoke `2.922s` | Complete |
| `PHASE_03` | `LIVE_VERIFIED` | SNS alerts, `compression` & `lease` log metric filters, extended alarms, UI Reliability/Alarms panels | `terraform/reliability.tf`, `cloudwatch.tf`, `dashboard.tf`, `backend/monitoring.py`, `frontend/src/charts.tsx` | SNS sub confirmed; `E03`–`E06` alarms fired accurately on AWS | Complete |
| `PHASE_04` | `LIVE_VERIFIED` | Parameterized `dev`/`prod` profiles & remote S3 `.tfbackend` templates; zero-drift live `dev` | `terraform/environments/{dev,prod}.tfvars`, `*.tfbackend.example`, `variables.tf` | `economy`, `mixed_spot`, `auto_zero`, `isolated` all applied cleanly on live `dev`; final `No changes.` | Remote S3 state migration & optional `prod` apply require explicit approval |
| `PHASE_05` | `LIVE_VERIFIED` | `economy`/`isolated` PrivateLink VPC endpoints, optional CMK KMS, secret/IaC scanner, RBAC negative tests | `terraform/kms.tf`, `network.tf`, `s3.tf`, `sqs.tf`, `dynamodb.tf`, `scripts/security_scan.py` | `E12` RBAC/404/403 & `E14` private-subnet KMS verified live (PRs #27, #30, #31) | Complete (restored to `economy` low-cost `dev` baseline) |
| `PHASE_06` | `LIVE_VERIFIED` | `auto_zero` (`min=0`) scaling mode, SQS `wake_zero` (`ExactCapacity=1`), conservative `idle` scale-in | `terraform/autoscaling.tf`, `cloudwatch.tf` | `E04` (`1→0` in `179.0s`), `E05` (`0→1` wake, processed & drained `0/0`) | Restored to `worker_mode=auto` (`min=1`) for fast viva demo |
| `PHASE_07` | `LOCALLY_VERIFIED` | `backlog_per_worker` metric-math step scaling strategy | `terraform/autoscaling.tf`, `cloudwatch.tf`, `tests/v2_profiles.tftest.hcl` | `v2_profiles.tftest.hcl` passes; live `dev` tested with default `queue_depth` (`E03`: `1→5` in `77.16s`) | Optional live switch if desired |
| `PHASE_08` | `LIVE_VERIFIED` | Environment-agnostic DLQ observer archiving JSON to S3 (`dlq-archive/`), `PERMANENT`/`OPERATIONAL` taxonomy, SNS summary, retry UI/API | `backend/observer.py`, `backend/jobs.py`, `backend/api.py`, `worker/errors.py`, `frontend/src/images.tsx` | `E06` verified corrupt DLQ archive + `409` guard + operational retry `202` → `COMPLETED` | Complete |
| `PHASE_09` | `LIVE_VERIFIED` | Multi-variant `JPEG/PNG/WEBP` (`150/400/800`, `contain`/`crop`, EXIF strip), S3 `ChecksumSHA256` crash reuse, UI controls | `worker/{config,image_processor,storage_service,database}.py`, `backend/{contracts,signing,openapi.yaml}`, `frontend/src/*` | `E01` (`7.7s`), `E02` (`9/9` variants `5.59s`), `E07` idempotency, `E08` kill recovery, `E09` `variant_reused` | Complete |
| `PHASE_10` | `LIVE_VERIFIED` | `mixed_spot` (`FARGATE` + `FARGATE_SPOT`), S3 object expiration, ECR retention lifecycle, FinOps cost estimate | `terraform/ecs.tf`, `s3.tf`, `ecr.tf`, `docs/evaluation/cost-estimate.md` | `E13` verified `FARGATE` + `FARGATE_SPOT` running `rev 6` (`smoke_test` `3.703s`, PR #29) | Restored to `on_demand`; Pricing Calculator link optional |
| `PHASE_11` | `LIVE_VERIFIED` | Offline CI gates + 14 live AWS experiments (`E01`–`E14`) executed against `pixelflow-dev` | `tests/unit/test_*.py`, `tests/api/test_*.py`, `frontend/tests/*.spec.ts` | `PixelFlow CI` [`49367976751`](https://github.com/SyedAsad108/PixelFlow/actions/runs/49367976751) green + `E01`–`E14` passed | Complete |
| `PHASE_12` | `LIVE_VERIFIED` | `README.md`, 3 Mermaid views + 13 ADRs, demo runbook, rubric scorecard, progress tracker | `README.md`, `docs/architecture-decisions.md`, `docs/demo-walkthrough.md`, `docs/evaluation/*` | All docs synchronized with live `E01`–`E14` & GHA run evidence | Ready for viva walkthrough |
