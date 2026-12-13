# PixelFlow — Event-Driven, Auto-Scaling Image Processing Platform

[![PixelFlow CI](https://github.com/SyedAsad108/PixelFlow/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/SyedAsad108/PixelFlow/actions/workflows/ci.yml)
[Live demonstration runbook](docs/live-deployment-demo.md) · [Release controls](docs/releases.md) · [Measured results](docs/benchmark-results.md) · [Dashboard](docs/frontend.md) · [OpenAPI](backend/openapi.yaml) · [Progress](PROGRESS.md)

Generating previews in an upload request makes users wait for decoding and resizing. A burst of uploads can also overwhelm a fixed pool. PixelFlow accepts the original in private S3 storage, buffers work in SQS and lets independent Python workers produce JPEG thumbnails. The goals are to bound processing, survive retries and measure when adding workers actually helps.

| Component | Verified scope |
|---|---|
| AWS data path | Direct S3 uploads exercised in Mumbai. The Fargate service is idle at zero. Revision 2 still has 10 MiB. The reviewed local target is 25 MiB (26,214,400 bytes) and 16 million pixels. |
| Browser demo | React and TypeScript process up to 25 MiB locally. Images stay in browser storage, monitoring is simulated and benchmarks come from archived runs. [Desktop](docs/evidence/phase-8b-overview.png) · [Mobile](docs/evidence/phase-8b-mobile.png) |
| Website | AWS account verification blocked CloudFront. The private S3 origin contains 36 verified files. **No public site URL exists.** [Incident and recovery](docs/phase-8c.md) |
| API | Ten locally tested Lambda routes with a typed contract. Authentication, hosted API and a live browser-to-AWS journey remain pending. |
| Delivery | CI runs on main pushes, PRs to main and manual dispatch. Worker deployment is manual and disabled. OIDC provisioning, live rollout and recovery evidence remain pending. Terraform state is local. |

[Architecture review](docs/architecture-review.md) · [Threat model](docs/security-review.md) · [Original evaluation audit](docs/rubric-audit.md) · [Viva practice](docs/viva-practice.md)

**Compute and temporary monitoring are off by default.** Use the [scaling runbook](docs/autoscaling.md) to select a supervised mode. Automatic mode scales from one to five workers. Fixed modes use one or five workers. Keep local consumers off during cloud demonstrations.

## Required implementation checklist

| Requirement | Where to verify it |
| --- | --- |
| 1. S3 object creation → SQS with a DLQ | [Terraform routing](terraform/sqs.tf) · [Corrupt uploads reaching the DLQ](docs/evidence/phase-6-live.txt) |
| 2. Container on Fargate polls SQS and writes S3 thumbnails | [Worker](worker/worker.py) · [Downloaded and checked 102 thumbnails](docs/evidence/phase-5-live.txt) |
| 3. ECS scales using SQS `ApproximateNumberOfMessagesVisible` | Verified twice, 1 → 5 → 1. [Alarm](terraform/cloudwatch.tf) · [Scaling policies](terraform/autoscaling.tf) · [Measurements](docs/benchmark-results.md) |
| 4. Metadata in DynamoDB | [State transitions](worker/database.py) · [Sample batch](docs/evidence/phase-4-batch.json) |
| 5. Terraform provisioning and CI worker deployment | [Terraform](terraform/) manages infrastructure. [CI](.github/workflows/ci.yml) checks releases. [CD](.github/workflows/deploy.yml) is implemented and awaits a live demonstration. The deployed image was published locally. |

[Compare the measured scaling runs](docs/evidence/phase-7/index.html) or [view the Phase 6 CloudWatch demonstration](docs/evidence/phase-6-charts/index.html). Both reports work offline.

## Deployed infrastructure

```mermaid
flowchart LR
    A[Upload] --> B[Private S3 originals]
    B -->|ObjectCreated| C[SQS Standard jobs]
    C -->|Receive limit exhausted| D[SQS dead-letter queue]
    I[Private ECR image] --> W[ECS Fargate worker]
    W -->|Long poll| C
    W -->|JSON logs| L[CloudWatch Logs]
    L -->|Metric filters| M[CloudWatch dashboard and alarms during demo]
    C -->|SQS metrics| M
    D -->|Visible messages| M
    W -->|ECS utilization and Container Insights| M
    M -->|Backlog and idle alarms in auto mode| P[Application Auto Scaling]
    P -->|Set desired count within bounds| W
    C -->|Bucket and key| W
    B -->|Download original| W
    W -->|Write JPEG| E[Private S3 thumbnails]
    W -->|Claim, renew and complete| J[DynamoDB jobs]
    W -->|Delete after commit| C
    D -->|Inspect without deleting| R[Local DLQ reconciler]
    R -->|Record terminal failure| J
    G[AWS Budgets] -->|Actual spend above USD 4 and 5| H[Email]
```

Read the [infrastructure runbook](docs/infrastructure.md) for private state, costs, Terraform and cleanup. Use the [worker guide](docs/worker.md) to run the consumer. See [Phase 4 verification](docs/metadata.md) to inspect the five sample records and run the DLQ reconciler. No background process is installed. Only the private input bucket sends notifications.

## Run locally in PowerShell

Use Python 3.12, Git and PowerShell 7. Node 24 with npm is required for the UI, Docker with Linux containers for image checks, and Terraform 1.15.5 for the tested infrastructure commands. AWS CLI v2 and a verified profile are needed only for live operations. Start at the repository root.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements-dev.lock
```

Run the tests and try one valid and one deliberately damaged file. A new directory per run keeps previous results intact.

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m pytest tests/unit tests/api -W error -q
$demo = "samples/run-$([guid]::NewGuid())"
& $python load-testing/generate_images.py --output "$demo/valid" --count 9
& $python load-testing/generate_corrupted.py --output "$demo/corrupt"
& $python -m worker "$demo/valid/image-00001.jpg" "$demo/thumb.jpg"
& $python -m worker "$demo/corrupt/truncated.jpg" "$demo/rejected.jpg"
$LASTEXITCODE
Test-Path "$demo/rejected.jpg"
```

The first invocation prints JSON and creates a **300 × 225** JPEG from an **800 × 600** JPEG. The second prints `INVALID_IMAGE` on stderr, returns **1** and leaves `Test-Path` at **False**. An existing output file or invalid configuration returns **2**. Use [the testing guide](docs/testing.md) for individual tests, troubleshooting and evidence capture.

## Dashboard and local API

```powershell
& $python scripts/package_api.py
& $python -m pytest -q tests/api
Set-Location frontend
npm.cmd ci
npm.cmd run lint
npm.cmd run build
npm.cmd test
npm.cmd run dev
```

Open the printed localhost URL. The Playwright tests default to installed Chrome. For the bundled browser, run `npx.cmd playwright install chromium` and set `$env:PIXELFLOW_BROWSER='chromium'` before testing. Use Ctrl+C and return to the repository root. The API signs the exact allowed content length and checksum. The worker verifies bytes and dimensions after transfer. The local API tests invoke Lambda with gateway events. See the [API guide](docs/backend.md) for reservations, owner checks, presigned transfers and pagination. Regenerate types with `npm.cmd run types` under frontend.

## Container and CI/CD

```powershell
docker build --platform linux/amd64 --provenance=false -t pixelflow-worker:local worker
docker run --rm --network none --read-only --cap-drop=ALL pixelflow-worker:local --help
& $python scripts/check_image.py (git rev-parse HEAD)
```

The last command scans a commit-labelled build. Run it on a clean checkout. The [worker guide](docs/worker.md) describes a real queue consumer, which requires authorized AWS access. CI runs Ruff, mypy, pytest, API packaging, ESLint, TypeScript, Vite, Playwright, all Terraform roots and Trivy. An authorized main release uses short-lived OIDC credentials, an immutable SHA tag and an ECS digest. [Release controls and failure rehearsal](docs/releases.md) explain exactly what to show and which actions remain disabled.

## Infrastructure and safe cleanup

After packaging the API and building the UI, use a **fresh checkout for offline validation** with no live state or credentials. The API shares the main root. These tests use mocked providers.

```powershell
foreach ($root in 'terraform','infra/site','infra/state') {
  terraform "-chdir=$root" fmt -recursive -check
  terraform "-chdir=$root" init -backend=false -input=false -lockfile=readonly
  terraform "-chdir=$root" validate
  terraform "-chdir=$root" test
}
```

For the existing environment, use its original machine and verified private state. Stop if the state is missing. In `terraform`, dot-source `./session.ps1` with `-ProfileName` and `-ExpectedAccount` as described in the [runbook](docs/infrastructure.md). Supply budget email and other reviewed inputs privately, run `terraform plan -out=$planPath`, then inspect `terraform show $planPath`. Only after explicit approval of that exact plan may an operator run `terraform apply $planPath`. A new account requires ECR bootstrap and publication of a reviewed image before resolving the worker tag. State bootstrap is a separate proposal. Never use empty state for an existing deployment.

Return supervised workers to zero, remove temporary monitoring and delete only the test prefix after collecting proof and obtaining cleanup approval. Check retained log groups, ECR images, task revisions, queues, objects, table data and the separate private site before any approved teardown. Never delete state to clean up. The [historical cost model](docs/containers.md) estimates about USD 0.018 per worker-hour with IPv4 before credits, plus logs, storage and requests. The USD 5 budget alerts at 80% and 100% and cannot stop spending.

## What the measurements show

On identical 1,000-image bursts, one ready worker took **234.16 s**, automatic 1–5 took **194.41 s**, and five ready workers took **47.93 s**. The automatic run spent most of the burst waiting for scale-out. One trial per mode, synthetic JPEGs, 25 upload threads and no artificial delay limit generalization. The fixed-five timer excludes startup. See [method and percentiles](docs/benchmark-results.md) and [scaling settings](docs/autoscaling.md).

S3 notifications may repeat. Conditional DynamoDB claims, lease renewal and deterministic output keys protect processing. The worker acknowledges only after completion. Failed attempts become visible again and the default receive limit is three. Inspect the DLQ and reconcile terminal jobs before considering controlled replay. [Recovery procedure](docs/metadata.md) · [Dashboard, alarms and log queries](docs/observability.md). Separate execution, task and release roles limit access. Buckets stay private and the worker runs without root or a writable root filesystem.

Run `python scripts/audit_evidence.py` to check **7,110 unique uploads, 7,100 completions, ten failures and three replays**. The public archive replaces infrastructure identifiers, request details and workstation paths. The verifier pins the public manifest. Earlier audit reports record the pre-redaction signature. Timings, workload keys and result counts are preserved.

## What happens to the pixels

```mermaid
flowchart LR
    A[Source bytes] --> B{Size and format checks}
    B -->|Pass| C[Verify and decode]
    B -->|Reject| F[Typed validation error]
    C -->|Damage| F
    C -->|Valid| D[Apply EXIF orientation]
    D --> E[Fit inside bounding box]
    E --> G[Composite on white]
    G --> H[JPEG bytes and metadata]
```

1. The CLI reads at most the configured byte limit plus one byte. The extra byte distinguishes an exact fit from an oversized file. The processor checks the actual contents, so a text file renamed to JPEG fails.
2. Pixel count is width × height. A small compressed file can require several full-size buffers during decoding and rotation. WebP receives an early canvas check because its decoder can allocate during open. Pillow's own decompression warnings and errors also reject input.
3. Structural verification can miss a truncated stream. PixelFlow reopens the verified bytes and forces a full decode. It accepts still JPEG, PNG and WebP. Animated inputs are rejected to avoid silently discarding frames.
4. EXIF orientation describes how to display the stored pixels. Apply it before resizing. For a 1200 × 800 image, the scale factor is `min(1, 300/1200, 300/800) = 0.25`, giving 300 × 200. Pillow's Lanczos filter handles integer rounding and preserves small images.
5. JPEG has no alpha channel. Transparent pixels are blended with white after resizing. The output is RGB and omits the input EXIF. A tiny source can produce a larger JPEG because encoding has overhead.

## Python interface

```python
from pathlib import Path
from worker.image_processor import ImageValidationError, process_image

try:
    result = process_image(Path("samples/valid/image-00001.jpg").read_bytes())
except ImageValidationError as error:
    print(error.code, str(error))
else:
    print(result.metadata)
    print(len(result.thumbnail))
```

The example uses the default valid dataset created by `python load-testing/generate_images.py`. For untrusted files use the bounded CLI reader or enforce the same limit before reading into memory. The library accepts bytes and returns an `ImageResult`. It never reads paths or makes network calls. The queue consumer passes downloaded bytes to this same function.

| Metadata | Meaning |
| --- | --- |
| `originalFormat`, `originalWidth`, `originalHeight`, `originalSize` | Detected format, stored dimensions before orientation, encoded bytes |
| `thumbnailFormat`, `thumbnailWidth`, `thumbnailHeight`, `thumbnailSize` | Actual JPEG dimensions after rotation and resizing, encoded bytes |
| `processingTimeMs` | Whole milliseconds from function entry through JPEG encoding, using a monotonic clock. Excludes disk, network and queue time. Can be zero for tiny inputs. |

## Configuration for local processing

Pass `ImageConfig(...)` as the second argument for explicit settings, or set process environment variables. [The example](.env.example) lists defaults. No dotenv loader is needed.

| Variable | Default | Purpose |
| --- | ---: | --- |
| `THUMBNAIL_WIDTH` | 300 | Maximum width in pixels |
| `THUMBNAIL_HEIGHT` | 300 | Maximum height in pixels |
| `JPEG_QUALITY` | 85 | Integer from 1 to 100 |
| `MAX_IMAGE_BYTES` | 26214400 | Input limit of 25 MiB |
| `MAX_IMAGE_PIXELS` | 16000000 | Decoded area limit, including the boundary |

All values must be positive integers. The limits are local starting points. Actual worker memory use must be measured before deployment.

```powershell
$env:THUMBNAIL_WIDTH = '160'
& $python -m worker "$demo/valid/image-00001.jpg" "$demo/smaller.jpg"
Remove-Item Env:THUMBNAIL_WIDTH
```

With the other defaults this produces 160 × 120. Use the same demo variables and a session with no previous width override.

## Repository map

| Path | Responsibility |
| --- | --- |
| [frontend/](frontend/) · [Dashboard guide](docs/frontend.md) | React and TypeScript UI, local fixture adapter, API contract types, browser tests and archived benchmark comparison |
| [backend/](backend/) · [API tests](tests/api/) | HTTP API v2 Lambda handler, upload reservations, private transfers, owner queries, operator telemetry and isolated worker integration |
| [worker/image_processor.py](worker/image_processor.py) | Validation, transformation and timing with Pillow |
| [Dockerfile](worker/Dockerfile) · [ECS](terraform/ecs.tf) · [Network](terraform/network.tf) · [IAM](terraform/iam.tf) | Linux container, service, private image, network and role boundaries |
| [worker/config.py](worker/config.py) · [worker/__main__.py](worker/__main__.py) | Validated settings and local file adapter |
| [worker/worker.py](worker/worker.py) · [queue_service.py](worker/queue_service.py) · [storage_service.py](worker/storage_service.py) | Consumer, event parsing, S3 reads and writes, JSON logs and acknowledgments |
| [database.py](worker/database.py) · [heartbeat.py](worker/heartbeat.py) · [reconcile.py](worker/reconcile.py) | Conditional writes, expiring claims, SQS visibility and DLQ reconciliation |
| [worker/requirements.txt](worker/requirements.txt) · [requirements-dev.txt](requirements-dev.txt) | Pillow for transformations, Boto3 for AWS and pytest for development |
| [load-testing/](load-testing/) | Seeded generators, concurrent S3 benchmarks, CloudWatch evidence and comparisons |
| [tests/unit/](tests/unit/) | Processor, generator, batch and command-line checks |
| [terraform/](terraform/) | Private S3 buckets, SQS jobs and DLQ, policies, routing, DynamoDB, budget, outputs and mock tests |
| [tests/integration/](tests/integration/) | Separate opt-in AWS checks for routing and worker behavior |
| [docs/](docs/) | Verification instructions and local test evidence |

[Infrastructure roots](infra/) include the independent site and state proposals. [Scripts](scripts/) package the API, audit results, scan images and release the worker. [GitHub workflows](.github/workflows/) define automation.

Git ignores generated samples, Python environments, private variables, state and plans. See [progress](PROGRESS.md) for verified results and remaining work.
