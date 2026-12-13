# PixelFlow — Event-Driven, Auto-Scaling Image Processing Platform

**Phase 8C · [CloudFront deployment status and recovery](docs/phase-8c.md)**  
AWS account verification blocked distribution creation. The private S3 site files were verified. Use the local dashboard below. The new 25 MiB limit is tested locally. The idle deployed ECS revision retains its previous 10 MiB setting.

**Evaluation readiness · 13 December 2026**  
[Rubric scorecard](docs/rubric-scorecard.md) · [Evidence and gaps](docs/rubric-audit.md) · [Remediation plan](docs/remediation-plan.md) · [Architecture](docs/architecture-review.md) · [Threat model](docs/security-review.md) · [Viva practice](docs/viva-practice.md)

**Phase 8B · Local dashboard** · [Run and test the interface](docs/frontend.md) · [Desktop](docs/evidence/phase-8b-overview.png) · [Mobile](docs/evidence/phase-8b-mobile.png) · [Browser tests](frontend/tests/)

From `frontend`, run `npm.cmd ci` and `npm.cmd run dev`, then open the displayed localhost URL. The six views use browser storage, simulated monitoring and read-only AWS benchmark results. No AWS credentials are needed.

**Phase 8A · Local API verified** · [API guide](docs/backend.md) · [OpenAPI](backend/openapi.yaml) · [149 passing tests](docs/evidence/phase-8a-local.txt)

The direct-upload pipeline has live AWS evidence. All ten backend routes have local tests. A live authenticated browser journey, Git-triggered deployment, rollback and independent cloud recreation remain open. Run `python scripts/audit_evidence.py` from this directory for a read-only cross-check of the historical experiments. It uses the Python standard library and requires no AWS credentials.

**Phase 7 · Queue-based scaling** | [Scaling runbook](docs/autoscaling.md) · [Monitoring and viva guide](docs/observability.md) · [ECS deployment guide](docs/containers.md) · [Metadata and recovery](docs/metadata.md) · [Project brief](PROJECT_SPEC.md) · [Progress](PROGRESS.md) · [Worker guide](docs/worker.md)

PixelFlow turns an S3 upload into a JPEG thumbnail asynchronously. A Python worker runs locally or in ECS Fargate in Mumbai, consumes SQS notifications, and records job state in DynamoDB. SQS buffers pending work when no consumer is running. An expired claim allows a replacement worker to recover unfinished jobs.

**Compute and temporary monitoring are off by default.** Use the [scaling runbook](docs/autoscaling.md) to select a supervised mode. Automatic mode scales from one to five workers. Fixed modes use one or five workers. Keep local consumers off during cloud demonstrations.

## Required implementation checklist

| Requirement | Where to verify it |
| --- | --- |
| 1. S3 object creation → SQS with a DLQ | [Terraform routing](terraform/sqs.tf) · [Corrupt uploads reaching the DLQ](docs/evidence/phase-6-live.txt) |
| 2. Container on Fargate polls SQS and writes S3 thumbnails | [Worker](worker/worker.py) · [Downloaded and checked 102 thumbnails](docs/evidence/phase-5-live.txt) |
| 3. ECS scales using SQS `ApproximateNumberOfMessagesVisible` | Verified twice, 1 → 5 → 1. [Alarm](terraform/cloudwatch.tf) · [Scaling policies](terraform/autoscaling.tf) · [Measurements](docs/benchmark-results.md) |
| 4. Metadata in DynamoDB | [State transitions](worker/database.py) · [Sample batch](docs/evidence/phase-4-batch.json) |
| 5. Terraform provisioning and CI worker deployment | [Terraform](terraform/) manages infrastructure. **CI deployment remains outstanding for Phase 9.** The current image was published from the local workspace. |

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

Start in the `pixelflow` repository. The prepared workspace already has a Python 3.12 virtual environment. On a fresh checkout with Python 3.12 installed, create it first.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

Run the tests and try one valid and one deliberately damaged file. A new directory per run keeps previous results intact.

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m pytest tests/unit -q
$demo = "samples/run-$([guid]::NewGuid())"
& $python load-testing/generate_images.py --output "$demo/valid" --count 9
& $python load-testing/generate_corrupted.py --output "$demo/corrupt"
& $python -m worker "$demo/valid/image-00001.jpg" "$demo/thumb.jpg"
& $python -m worker "$demo/corrupt/truncated.jpg" "$demo/rejected.jpg"
$LASTEXITCODE
Test-Path "$demo/rejected.jpg"
```

The first invocation prints JSON and creates a **300 × 225** JPEG from an **800 × 600** JPEG. The second prints `INVALID_IMAGE` on stderr, returns **1** and leaves `Test-Path` at **False**. An existing output file or invalid configuration returns **2**. Use [the testing guide](docs/testing.md) for individual tests, troubleshooting and evidence capture.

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

## Configuration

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

Git ignores generated samples, Python environments, private variables, state and plans. See [progress](PROGRESS.md) for verified results and remaining work.
