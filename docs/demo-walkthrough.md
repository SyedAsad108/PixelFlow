# PixelFlow 2.0 · 10–15 Minute Live Demonstration Runbook

**Live Public URL:** `https://pixelflow-dev-web-ae8b2ae7e6ad.s3.ap-south-1.amazonaws.com/index.html`  
**Region:** `ap-south-1` (Mumbai) · **Account:** `184375956977`

---

## Sequence 01–20 · Interactive Technical Demonstration

### Part 1 · Cloud Posture & Security Verification (Minutes 0–3, Terminal)
1. **01 — Active Identity & Deployed Revision**: Confirm short-lived assumed role (`pixelflow-temporary` -> `PixelFlowTemporaryAdmin`) and verify running ECS revision (`MAX_IMAGE_BYTES=26214400`, `MAX_IMAGE_PIXELS=16000000`, `ENABLE_LIVENESS=true`).
2. **02 — Terraform Profiles & Zero-Drift Readiness**: Point out `terraform/environments/dev.tfvars` (`economy`, `on_demand`) vs `prod.tfvars` (`isolated` 2-AZ private subnets + VPC endpoints, KMS CMK, PITR, `mixed_spot`, DLQ reconciler) and show 41 passing Terraform mock assertions.
3. **03 — Unauthenticated API Lockdown**: Curl `GET https://y1hwd4ez7i.execute-api.ap-south-1.amazonaws.com/health` without JWT -> `401 Unauthorized` (API Gateway JWT authorizer stops unauthenticated traffic before Lambda).
4. **04 — CI/CD & Supply Chain Controls**: Show `.github/workflows/ci.yml` + `release-pipeline.yml`: zero static AWS keys, Trivy CVE blocking, CycloneDX SBOM export, Cosign signing, `smoke_test.py` functional gate, Automated Rollback B, and `production` approval gate promoting identical `@sha256` digest.

### Part 2 · Cognito Auth & Live Dashboard (Minutes 3–6, Browser)
5. **05 — Login & Session Persistence**: Open the live URL, sign in via Cognito Hosted UI OAuth2 PKCE, note 60-minute access/ID token auto-refresh across a 24-hour refresh window, and press **F5** to prove reload persistence without signing out.
6. **06 — Overview & Strict Batch/Workspace Separation**: Review **Overview**, then navigate to **Upload images** (`#upload`). Verify **LIVE** auto-polling every 4 seconds (`GET /metrics`), **Current batch** cleanly at `0`, and **Overall workspace** historical totals separately below.
7. **07 — Multi-Variant Upload Configuration**: Open **Customize outputs** (or click **Multi-variant preset (150/400/800)**) to select multiple formats (`JPEG` + `WEBP`), multiple sizes (`150`, `400`, `800`), quality, `contain` vs `crop`, and EXIF stripping.
8. **08 — Controlled Direct-to-S3 Transfer**: Upload a batch containing `20–50+` JPEGs/PNGs/WebPs (and optionally 1 intentionally corrupt `.jpg` file). Show browser presigned PUT concurrency (`8` S3 PUTs, `4` API slots), progress tracking, and `POST /batches/{batchId}` upload confirmation.

### Part 3 · Real-Time Pipeline, Scaling & Reliability (Minutes 6–11, Browser + CLI)
9. **09 — Live 4-Stage Pipeline Progression**: Without refreshing, track `Upload -> SQS Queue -> ECS Fargate -> Results` animated stages + the Dual Live Graph (`Waiting` vs `Running Workers`).
10. **10 — Scale-Out & Autoscaling Events**: When running burst load (`>= 20` queued messages), highlight real CloudWatch Alarm evaluation (`1/1 × 60s`) and Application Auto Scaling activity timestamps inside the **Recent autoscaling events** panel (`+1`/`+2`/`+4`, `30s` cooldown).
11. **11 — Scale-to-Zero (`AUTO_ZERO`) Readiness**: Explain `worker_mode = "auto_zero"` (`min=0` -> `$0.03/mo` idle) with CloudWatch metric-math alarm `wake_zero` (`IF(running==0 AND (waiting+busy)>=1, 1, 0)`) and `scripts/smoke_test.py --scale-if-zero` safe wake+restore.
12. **12 — Multi-Variant Inspection & Downloads**: Open **Gallery** (`#gallery`) -> click a newly completed multi-variant image -> switch tabs (`JPEG 150px`, `WEBP 800px`), compare file size savings (`%` compression reduction), and download single or all variants via time-limited signed `GET` URLs.
13. **13 — Private Original Isolation**: Demonstrate that original uploads never accept unauthenticated public URLs and EXIF metadata (such as camera model tags) is stripped from public thumbnails.
14. **14 — Monitoring, Alarms & Log Filters**: Visit **Monitoring** (`#monitoring`) to inspect ECS CPU/Memory, P95 processing latency, **Reliability & compression savings** (`Retries`, `DuplicateEvents`, `LeaseConflicts`, `LeaseRecoveries`, `Bytes saved`), and **CloudWatch alarms & incidents** routed to SNS.

### Part 4 · DLQ Recovery, Benchmarks & Wrap-Up (Minutes 11–14)
15. **15 — Failure Classification (`PERMANENT` vs `OPERATIONAL`)**: Visit **Failed jobs** (`#failures`) -> click a corrupt file (`INVALID_IMAGE` -> `PERMANENT` badge, retry button suppressed) vs an operational failure (`OPERATIONAL` badge -> click **Retry failed job** invoking `POST /failures/{imageId}/retry`).
16. **16 — Non-Deleting DLQ Archival**: Explain `backend/observer.py`: archives DLQ payloads to `dlq-archive/{imageId}/{messageId}.json` before marking DynamoDB `FAILED`, preserves DLQ evidence, and never overwrites `COMPLETED` records.
17. **17 — Benchmark Comparison**: Open **Benchmarks** (`#benchmarks`) to compare `LT-03` (`1` worker, `234.16 s`), `LT-04` (`auto 1–5`, `194.41 s`), and `LT-05` (`5` ready workers, `47.93 s`, `4.89x` speedup).
18. **18 — Resilience Proof (`LT-07` / `StopTask` + Crash Recovery)**: Cite mid-burst `StopTask` recovery (`0` lost jobs of `500`) and unit-verified partial multi-variant S3 `ChecksumSHA256` reuse recovery.
19. **19 — FinOps & Budget Controls**: Review [docs/evaluation/cost-estimate.md](evaluation/cost-estimate.md) showing `~$0.22–$0.26` 4-hour demo spend vs `$5.00/mo` AWS Budget, `$0` NAT cost, `AUTO_ZERO` 99.6% idle savings, and `FARGATE_SPOT` burst discounts.
20. **20 — Safe Cleanup**: Confirm zero unintended cloud changes remain pending outside explicit user authorization.
