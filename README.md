# PixelFlow — Event-Driven, Auto-Scaling Image Processing Microservice

[![PixelFlow CI](https://github.com/SyedAsad108/PixelFlow/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/SyedAsad108/PixelFlow/actions/workflows/ci.yml)

**Live Website:** `https://pixelflow-dev-web-ae8b2ae7e6ad.s3.ap-south-1.amazonaws.com/index.html` (Mumbai · `ap-south-1`)  
[Complete Knowledge Base (PDF)](docs/project-knowledge-base/PixelFlow_Complete_Knowledge_Base.pdf) · [Architecture & 13 ADRs](docs/architecture-decisions.md) · [FinOps Cost Estimate](docs/evaluation/cost-estimate.md) · [70-Mark Rubric](docs/evaluation/rubric-mapping.md) · [Demo Runbook](docs/demo-walkthrough.md) · [Viva Guide](docs/viva-guide.md) · [OpenAPI 3.1](backend/openapi.yaml)

> **PixelFlow 2.0 Upgrade:** Adds single-build OIDC Dev->Prod CI/CD + functional `smoke_test.py` & Rollback B, `AUTO_ZERO` (`min=0`) & `backlog_per_worker` scaling, `ECONOMY`/`ISOLATED` VPC & optional KMS CMK profiles, `FARGATE_SPOT` burst capacity, environment-agnostic DLQ archival + classified retry, and configurable multi-variant (`JPEG`/`PNG`/`WEBP`, `150/400/800`, `contain`/`crop`) processing with partial-output crash recovery. See [docs/upgrade-progress.md](docs/upgrade-progress.md).

---

## 1. Project Overview & Problem Statement

Synchronous image resizing inside HTTP request handlers forces users to wait on CPU-intensive decoding, breaks under burst uploads, and wastes memory inside API servers.

PixelFlow solves this with a decoupled, event-driven cloud pipeline on AWS:

1. Authenticated users upload JPEG, PNG, or WebP images (up to **25 MiB / 26,214,400 bytes** and **16,000,000 decoded pixels**) directly from the browser into private Amazon S3 storage via short-lived presigned URLs.
2. Amazon S3 emits `ObjectCreated` events to an Amazon SQS Standard queue backed by a Dead-Letter Queue (DLQ).
3. Non-root containerized Python workers on Amazon ECS Fargate poll SQS, generate up to `300x300` proportional RGB JPEG thumbnails into a separate private S3 bucket, and record lifecycle state in Amazon DynamoDB.
4. CloudWatch alarms and Application Auto Scaling scale Fargate capacity (`1–5` tasks) using SQS `ApproximateNumberOfMessagesVisible`.
5. Infrastructure is defined declaratively with Terraform, verified with automated unit/API/browser/Terraform CI gates, and deployed via GitHub Actions OIDC federation without static AWS keys.

---

## 2. System Architecture

```mermaid
flowchart TB
    Browser["React SPA (Dark UI)\nS3 Static Website (HTTPS)\nPKCE + Auto Token Refresh"]
    Cognito["Amazon Cognito\nHosted UI + JWT Scopes"]
    APIGW["Amazon API Gateway v2\n11 JWT-Authorized Routes"]
    Lambda["AWS Lambda (Python 3.12)\nSigning, Batch Confirm, Queries, Metrics"]
    S3In["Private S3 Originals\nuploads/{batch}/{uuid}"]
    SQS["Amazon SQS Standard\nVisibility 120s · Retain 4d"]
    DLQ["Amazon SQS DLQ\nmaxReceiveCount = 3 · Retain 14d"]
    ECR["Amazon ECR\nImmutable SHA Tags + Scan"]
    ECS["Amazon ECS Fargate (1–5 tasks)\n0.25 vCPU · 512 MiB · Non-root 10001\n25 MiB / 16M px Guard"]
    S3Out["Private S3 Thumbnails\nthumbnails/{imageId}.jpg"]
    DDB["Amazon DynamoDB\npixelflow-dev-jobs\nbatchId & owner-created GSIs"]
    CW["Amazon CloudWatch\nDashboard, Alarms, Logs Insights"]
    AAS["Application Auto Scaling\nBacklog >= 20 (+1/+2/+4, 30s cd)\nIdle == 0 x 3m (-1)"]
    Budgets["AWS Budgets\nUSD 5 Monthly Alert"]
    GHA["GitHub Actions CI/CD\nOIDC Web Identity Federation"]

    Browser -->|OAuth2 PKCE| Cognito
    Browser -->|HTTPS API + JWT| APIGW
    APIGW --> Lambda
    Lambda -->|Presigned PUT/GET| Browser
    Lambda -->|Read/Write/Query| DDB
    Lambda -->|Queue & ECS Telemetry| CW
    Browser -->|Direct Encrypted PUT| S3In
    Browser -->|Signed GET| S3Out
    S3In -->|ObjectCreated| SQS
    SQS -->|3 Failed Receives| DLQ
    ECR -->|Execution Role Pull| ECS
    ECS -->|Long Poll & Heartbeat| SQS
    ECS -->|Read Original| S3In
    ECS -->|Conditional PUT IfNoneMatch=*| S3Out
    ECS -->|Fenced Lease & State| DDB
    ECS -->|Structured JSON Logs| CW
    SQS -->|Queue Depth Metrics| CW
    CW -->|Backlog & Idle Alarms| AAS
    AAS -->|Set Desired Tasks 1..5| ECS
    GHA -->|OIDC Push/Register/Deploy| ECR
    GHA -->|OIDC Release| ECS
    GHA -->|OIDC Publish Site| Browser
    Budgets -->|Spend Alerts| CW
```

---

## 3. AWS Services & Responsibilities

| AWS Service | Role in PixelFlow | Key Configuration |
| --- | --- | --- |
| **Amazon S3** | Private originals bucket, private thumbnails bucket, HTTPS static web hosting bucket | `AES256` SSE, Public Access Block enabled on data buckets, TLS-enforced bucket policies, S3 event notification exclusively on originals |
| **Amazon SQS** | Decouples S3 bursts from worker throughput with native dead-letter isolation | Standard queue (`120s` visibility timeout, `20s` long poll, SQS-managed SSE) + DLQ (`maxReceiveCount = 3`, `14d` retention) |
| **Amazon ECS Fargate** | Runs stateless containerized image-processing workers without managing EC2 hosts | Cluster `pixelflow-dev`, 2 AZ public subnets (no inbound SG rules), `0.25 vCPU` / `512 MiB`, non-root `10001:10001`, read-only rootfs, ECS health probe & task scale-in protection |
| **Amazon ECR** | Private immutable registry for worker container images | Immutable tags, `scan_on_push = true`, verified Linux/amd64 digests pinned at deploy |
| **Amazon DynamoDB** | Authoritative state machine, batch reconciliation, idempotency, and lease fencing | Pay-per-request `pixelflow-dev-jobs`, GSIs (`batchId-index`, `owner-created-index`), TTL attribute enabled |
| **Amazon CloudWatch** | Structured logs, metric filters, dashboard charts, queue alarms, and API telemetry source | Logs Insights saved queries (`pixelflow-dev/*`), 3-day default log retention, backlog/idle/age/dlq/error alarms |
| **AWS IAM** | Strictly scoped task, execution, Lambda, and GitHub OIDC deployment roles | Separate roles per stage, `iam:PassedToService` scoped to worker roles, GitHub OIDC `job_workflow_ref` + environment conditions |
| **Cognito + API GW + Lambda** | User workspace auth, presigned upload/download orchestration, and live telemetry | OAuth2 PKCE + `60m`/`2d` token auto-refresh, 11 JWT-scoped HTTP API v2 routes, `DAILY_UPLOAD_LIMIT=0` (dev), 4-slot client concurrency guard |

---

## 4. End-to-End Pipeline Workflow

1. **Batch Reservation & Upload**: User drops up to **10,000** images (`<= 25 MiB` each). The browser computes SHA-256 in chunks of 50 (`POST /uploads/batch`) with deterministic `Idempotency-Key` headers, receiving presigned S3 PUT tickets constrained by byte length, `Content-Type`, `x-amz-checksum-sha256`, and `If-None-Match: *`.
2. **Direct S3 Upload & Confirmation**: Up to 8 S3 PUTs upload bytes directly from browser to `pixelflow-dev-originals-*` in parallel (`retry = 5`). Each settled chunk calls `POST /batches/{batchId}` so DynamoDB sets `uploadedAt` only on objects verified uploaded (`UPLOAD_FAILED` otherwise), keeping Current Batch counters cleanly isolated from historical Workspace totals.
3. **SQS Dispatch & Worker Processing**: S3 triggers SQS -> Fargate workers long-poll SQS, conditionally claim jobs in DynamoDB with a fencing `leaseToken`, run a periodic `Heartbeat` renewing both DynamoDB `leaseUntil` and SQS visibility, validate/decode/resize via Pillow (`16M` pixel guard), upload thumbnails conditionally (`If-None-Match: *`), commit `COMPLETED`, and then delete SQS messages.
4. **Failure Isolation**: Corrupt files stay unacknowledged until `maxReceiveCount = 3` moves them to `pixelflow-dev-dlq`; `worker/reconcile.py` marks terminal `FAILED` without purging DLQ evidence.

---

## 5. Terraform Infrastructure & Deployment

Root stacks:
- [terraform/](terraform/) — Core pipeline: VPC/subnets, S3 originals/thumbnails, SQS/DLQ, DynamoDB, ECR, ECS Fargate, CloudWatch, Application Auto Scaling, API Gateway v2, Lambda, Cognito, Budgets, and worker CI/CD OIDC roles.
- [infra/submission/](infra/submission/) — Hosted HTTPS static S3 website bucket policy and OIDC `pixelflow-dev-site-publish` role (`release.sha256`).
- [infra/state/](infra/state/) — S3 state bucket template (`use_lockfile = true`, AES256, versioning, TLS-only).
- [infra/site/](infra/site/) — Private CloudFront OAC distribution template (unapplied; distribution creation blocked pending AWS account verification).

### Offline Validation & Recreation Workflow

```powershell
# 1. Package the 13-route Lambda zip & build UI assets
.\.venv\Scripts\python.exe scripts\package_api.py
npm --prefix frontend ci; npm --prefix frontend run build

# 2. Validate & run mocked Terraform suites across all 4 roots
foreach ($root in 'terraform', 'infra/site', 'infra/state', 'infra/submission') {
  terraform "-chdir=$root" fmt -check -recursive
  terraform "-chdir=$root" init -backend=false -input=false -lockfile=readonly
  terraform "-chdir=$root" validate
  if (Test-Path "$root/tests") { terraform "-chdir=$root" test }
}
```

### Planning & Applying Live Updates (Approved Plan Workflow)

```powershell
$env:AWS_PROFILE = "pixelflow-temporary"
$env:AWS_REGION  = "ap-south-1"
$env:TF_DATA_DIR = "$env:LOCALAPPDATA\PixelFlow\dev\terraform-data"

# Never apply without saving, reviewing, and approving the exact plan first:
terraform -chdir=terraform plan -out="$env:LOCALAPPDATA\PixelFlow\dev\submission\review.tfplan"
terraform -chdir=terraform show "$env:LOCALAPPDATA\PixelFlow\dev\submission\review.tfplan"
# After explicit approval:
terraform -chdir=terraform apply "$env:LOCALAPPDATA\PixelFlow\dev\submission\review.tfplan"
```

*State Posture*: Live Terraform state currently resides locally (`$env:LOCALAPPDATA\PixelFlow\dev\`) using `backend "local" {}`. Remote S3 state bootstrap and state migration plans are prepared separately before applying (see Known Limitations).

---

## 6. CI/CD Workflows

| Workflow | Trigger | Security Controls & Gates |
| --- | --- | --- |
| [**PixelFlow CI**](.github/workflows/ci.yml) | Pull requests to `main`, pushes to `main` | Read-only token; enforces `pip check`, `ruff check`, `ruff format --check` (`62` Python files), `mypy --explicit-package-bases` (`62` files), `scripts/security_scan.py`, `scripts/audit_evidence.py`, **`237`** pytest tests (`-W error`), `eslint`, `tsc`, OpenAPI schema diff check, Vite `--mode live` build manifest verification, Chrome Playwright E2E/WCAG (**`24`** specs), `terraform fmt/validate/test` (**`44`** tests across 4 roots), and Trivy worker container + CycloneDX SBOM scan |
| [**Release Pipeline**](.github/workflows/release-pipeline.yml) | Path-filtered `main` push & `workflow_dispatch` | Single-build Docker -> Trivy CVE gate + SBOM -> ECR immutable push -> Cosign sign -> OIDC Dev deploy + `scripts/smoke_test.py` + Rollback B -> protected `production` approval promoting identical `@sha256` digest |
| [**Release frontend**](.github/workflows/site.yml) | Protected `workflow_dispatch` on `main` | Verifies green `PixelFlow CI` on target SHA and `release.sha256` manifest hash; assumes `pixelflow-dev-site-publish` via OIDC (`job_workflow_ref` pinned), uploads verified immutable assets + `index.html`, and confirms live S3 bytes match SHA-256 |
| [**Release worker**](.github/workflows/deploy.yml) | Protected `workflow_dispatch` on `main` | 3-stage explicit approval (`publish` -> `register` -> `deploy` / `rehearse`); scans image with Trivy, pushes immutable SHA tag to ECR, registers 25 MiB revision with ECS health check, updates service with circuit-breaker rollback verification and `scripts/session_policy.py` scoped STS session policies |

---

## 7. Benchmark & Scaling Results

Archived Mumbai Phase 7 synthetic textured-JPEG benchmark results (`docs/benchmark-results.md`, verified by `scripts/audit_evidence.py`, 1 trial per case, 25 upload threads, 0.25 vCPU / 512 MiB per task):

| Case | Mode (Tasks) | Batch Size | Duration | Speedup vs 1 | Throughput | P95 Conversion | Scaling Notes |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| LT-01 | One (1) | 100 | 25.91 s | — | 3.86 img/s | 126 ms | Baseline warm task |
| LT-02 | One (1) | 500 | 116.95 s | — | 4.28 img/s | 132 ms | Sampled peak queue 459 |
| LT-03 | One (1) | 1,000 | 234.16 s | 1.00x | 4.27 img/s | 123 ms | Baseline 1-worker 1k |
| LT-04 | Auto (1–5) | 1,000 | 194.41 s | 1.20x | 5.14 img/s | 124 ms | Desired 5 at 163.75 s; all 5 running at 182.47 s; back to 1 at 884.42 s |
| LT-05 | Five (5) | 1,000 | 47.93 s | 4.89x | 20.87 img/s | 134 ms | Excludes initial task startup time |
| LT-06 | Auto (1–5) | 2,000 | 290.75 s | — | 6.88 img/s | 118 ms | Extra 4 handled 719 images; all 5 at 244.05 s; back to 1 at 948.19 s |
| LT-07 | StopTask | 500 | 155.90 s | — | 3.21 img/s | 123 ms | Task replaced mid-burst; 0 lost jobs (85 + 415) |
| LT-08 | Fault Mix | 1,000 + 10 | 370.61 s | — | — | 133 ms | 1,000 completed; 10 corrupt exhausted 3 attempts to DLQ |

**Key takeaway**: Once running, 5 workers deliver ~`4.9x` speedup (`20.87 img/s` vs `4.27 img/s`). Repeated post-deployment verification trials (`ONE-R1..R3` 100 images: mean `24.32 s`, stdev `0.72 s`, `4.12 img/s`; `AUTO-R1..R2` 1,000 images: mean `200.86 s`, stdev `8.91 s`, `4.98 img/s`, scale-out detect `165.09 s` mean, task startup `22.21 s` mean, return to 1 task `11.15 min` mean after completion) confirmed the single-run Phase 7 behaviour. CloudWatch SQS metric publication (`60 s`) + alarm evaluation + Fargate cold start consumes `~160–190 s`, so autoscaling mainly accelerates multi-thousand or sustained queues rather than tiny short bursts ([docs/benchmark-results.md](docs/benchmark-results.md)).

---

## 8. Security & Reliability Controls

- **Zero long-lived keys in Git**: Scoped OIDC trust policies on all GitHub Actions deployment roles + `AWS_EC2_METADATA_DISABLED=true` in CI.
- **Least-privilege buckets & network**: Originals and thumbnails buckets are private with `If-None-Match` conditional writes; Fargate workers run in public subnets solely for outbound AWS API access with **no inbound security group rules**, `UID/GID 10001`, `readonlyRootFilesystem = true`, and `drop = ["ALL"]` Linux capabilities.
- **File safety**: Size checks (`<= 26,214,400` bytes) + magic bytes/EXIF stripping + WebP pre-open dimension check + `<= 16,000,000` pixel guard prevent decompression bombs and malformed uploads.
- **Data & failure integrity**: Conditional DynamoDB `leaseToken` fencing, heartbeats, deterministic output keys, `DAILY_UPLOAD_LIMIT=0` for demo (with API Gateway throttling `50 req/s` / `100 burst`), and retained DLQ inspection (`pixelflow-dev-dlq` kept intact).

---

## 9. Live Demo URL & Verified Views

- **Public Website**: `https://pixelflow-dev-web-ae8b2ae7e6ad.s3.ap-south-1.amazonaws.com/index.html`
- Unified dark charcoal UI (`#080d19` canvas, `#10182d` cards) verified in Chrome across all six views (`Overview`, `Upload images`, `Gallery`, `Monitoring`, `Failed jobs`, `Benchmarks`) at desktop and `375px` mobile widths with live 4s polling (`GET /metrics`), Cognito PKCE 24h auto-refresh, and separated Current Batch vs Overall Workspace tracking.

---

## 10. Known Limitations

1. **S3 Website Hosting instead of CloudFront**: CloudFront distribution creation returns HTTP `403` awaiting AWS account verification; static site assets currently serve over HTTPS via the S3 endpoint configured in `infra/submission/`.
2. **AWS Account Service Quotas (`184375956977` / `ap-south-1`)**: Default account limits (`Lambda Concurrent executions = 10`, `Fargate On-Demand vCPU = 8.0`) cap concurrent API fan-out unless quota increases are requested. The React HTTP adapter limits simultaneous client API calls to `4` to avoid `503` throttling.
3. **Short-Burst Scaling Latency**: Raw `ApproximateNumberOfMessagesVisible` (`period = 60s`, `1/1`, threshold `>= 20`, `30s` cooldown) catches modest sustained queues earlier (`1 -> 2` at `43.0`, `2 -> 3` at `33.0`, `3 -> 5` at `267.0`), but CloudWatch's standard-resolution SQS publication + backfill evaluation still adds ~`126s` from minute-bucket start plus ~`21–37s` Fargate startup.
4. **Local Terraform State**: State currently lives locally on the deployment workstation until the reviewed `infra/state/` S3 remote backend bootstrap & state migration plan is approved.

---

## Repository Structure

```text
pixelflow/
├── .github/workflows/     # PixelFlow CI, Release frontend, Release worker (OIDC)
├── backend/               # HTTP API v2 Lambda handler, OpenAPI 3.1, signing, metrics
├── docs/                  # Technical guides, viva knowledge base (project-knowledge-base/), raw evidence archives
├── frontend/              # React/TypeScript SPA, HTTP/demo adapters, Playwright E2E/WCAG
├── infra/                 # Terraform roots: site (CloudFront), state (S3 backend), submission (live web/OIDC)
├── load-testing/          # Synthetic datasets, benchmark runner, CloudWatch/HTML reporter
├── scripts/               # API packager, Trivy image checker, OIDC session scoper, release CLI
├── terraform/             # Main AWS stack (VPC, S3, SQS/DLQ, DynamoDB, ECR, ECS, Alarms, API GW)
└── tests/
    ├── api/               # Offline API Gateway & Moto Lambda tests
    ├── integration/       # Opt-in live AWS tests (--run-live)
    └── unit/              # Offline Pillow, worker lifecycle, release & IaC tests
```
