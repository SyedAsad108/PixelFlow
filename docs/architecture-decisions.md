# PixelFlow 2.0 · Architecture Diagrams, Well-Architected Pillars & ADRs

This document captures the three-perspective architecture views (**System**, **User Flow**, and **Developer / CI-CD**), maps PixelFlow 2.0 to all **6 AWS Well-Architected Framework pillars**, and records **13 Architecture Decision Records (ADRs)**.

---

## 1. System Perspective Diagram (Production & Development Topology)

```mermaid
flowchart TB
    subgraph ClientTier["Client & Identity Tier"]
        Browser["React 19 SPA (Dark UI)\nS3 HTTPS / CloudFront Ready\nPKCE + Silent Refresh"]
        Cognito["Amazon Cognito User Pool\nOAuth2 Code + PKCE\n60m Access / 2d Refresh"]
    end

    subgraph ApiTier["Serverless Control Plane"]
        APIGW["API Gateway HTTP API v2\n13 JWT-Authorized Routes\n50 RPS / 100 Burst"]
        ApiLambda["Backend Lambda (Python 3.12)\nSign Presigned PUT/GET, Confirm Batch,\nRetry Policy, Telemetry Metrics"]
        ObsLambda["DLQ Reconciler Lambda\nEventBridge 5m Rule\nArchive JSON + Mark FAILED"]
    end

    subgraph DataTier["Storage & State"]
        S3In["Private S3 Originals\nuploads/{batch}/{uuid}\nSSE-AES256 or KMS CMK + Lifecycle"]
        S3Out["Private S3 Thumbnails & DLQ Archive\nthumbnails/{imageId}/{variantId}.{ext}\ndlq-archive/{imageId}/{messageId}.json"]
        DDB["DynamoDB Table\npixelflow-*-jobs\nimageId PK · batchId & owner-created GSIs · PITR"]
    end

    subgraph AsyncCompute["Asynchronous Processing & Scaling"]
        SQS["SQS Standard Queue\nVisibility 120s · Long Poll 20s"]
        DLQ["SQS Dead-Letter Queue\nmaxReceiveCount = 3 · Retain 14d"]
        subgraph VpcNet["VPC Networking (ECONOMY public-egress OR ISOLATED private + 6 Endpoints)"]
            ECS["ECS Fargate Workers\n0.25–0.5 vCPU · Non-root 10001 · RO Rootfs\nFARGATE + FARGATE_SPOT Capacity Strategy"]
        end
        ECR["Amazon ECR\nImmutable Digests + Trivy + Cosign"]
    end

    subgraph ObservabilityTier["Observability & Governance"]
        CW["CloudWatch Dashboard, 10 Alarms,\nLog Metric Filters & Logs Insights"]
        AAS["Application Auto Scaling\nQueue Depth / Backlog-Per-Worker + AUTO_ZERO"]
        SNS["Amazon SNS Topic\nAlarm & DLQ Failure Notifications"]
        Budgets["AWS Budgets ($5/mo Actual 80/100%)"]
    end

    Browser -->|OAuth2 PKCE| Cognito
    Browser -->|HTTPS + JWT| APIGW --> ApiLambda
    Browser -->|Presigned PUT| S3In
    Browser -->|Presigned GET| S3Out
    ApiLambda -->|TransactWrite / Query / Update| DDB
    ApiLambda -->|Manual Retry Requeue| SQS
    ApiLambda -->|Read Telemetry| CW
    S3In -->|ObjectCreated| SQS
    SQS -->|3 Failed Receives| DLQ
    ObsLambda -->|Non-deleting Poll| DLQ
    ObsLambda -->|Archive Payload| S3Out
    ObsLambda -->|Mark FAILED & Alert| DDB
    ObsLambda -->|Publish| SNS
    ECS -->|Long Poll & Heartbeat| SQS
    ECS -->|Download Original| S3In
    ECS -->|Conditional Variant PUT| S3Out
    ECS -->|Claim Lease & Commit| DDB
    ECS -->|Structured JSON Logs| CW
    ECR -->|Task Pull| ECS
    CW -->|Alarms| SNS
    CW -->|Step Scaling / Wake Zero| AAS --> ECS
    Budgets -->|Spend Alerts| SNS
```

---

## 2. User Flow Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant UI as React Frontend
    participant Cog as Cognito Hosted UI
    participant API as API GW + Lambda
    participant S3I as S3 Originals
    participant SQS as SQS + DLQ
    participant ECS as ECS Fargate Worker
    participant DDB as DynamoDB Jobs
    participant S3O as S3 Thumbnails

    User->>UI: Select batch (up to 10,000) & output preset (JPEG/PNG/WEBP, 150/400/800)
    UI->>Cog: OAuth2 Authorization Code + PKCE (auto-refresh across 24h)
    Cog-->>UI: JWT Access + ID + Refresh Tokens
    UI->>API: POST /uploads/batch (SHA-256, transform, Idempotency-Key)
    API->>DDB: TransactWriteItems (PENDING jobs, receipt fingerprint, batch anchor)
    API-->>UI: Presigned S3 PUT URLs (If-None-Match: *, Content-Length, ChecksumSHA256)
    UI->>S3I: Direct HTTPS PUT (max 8 concurrent, bounded retry)
    UI->>API: POST /batches/{batchId} (uploadedIds, failedIds)
    API->>DDB: Record uploadedAt cleanly (Current Batch reconciled)
    S3I-->>SQS: ObjectCreated event notification
    ECS->>SQS: Long poll (WaitTimeSeconds=20, Visibility=120s)
    ECS->>DDB: Conditional claim (leaseToken, attempts += 1, leaseUntil)
    ECS->>S3I: GetObject (If-Match originalETag)
    loop Every 20s while active
        ECS->>DDB: Renew leaseUntil (fenced by leaseToken)
        ECS->>SQS: Extend ChangeMessageVisibility
    end
    ECS->>ECS: EXIF transpose, strip metadata, resize contain/crop to variants
    ECS->>S3O: PutObject per variant (If-None-Match: *, ChecksumSHA256; verify on 412)
    ECS->>DDB: Conditional COMPLETED update (variants metadata, metrics)
    ECS->>SQS: DeleteMessage receipt
    User->>UI: Inspect variants, compression savings, or trigger retry on OPERATIONAL failures
    UI->>API: GET /images/{id}/thumbnail?variant=webp-400
    API-->>UI: 120s Presigned S3 GET URL
    UI->>S3O: Download verified derivative
```

---

## 3. Developer & CI/CD Pipeline Diagram

```mermaid
flowchart LR
    Dev["Developer Branch"] -->|Pull Request| CI["PixelFlow CI (ci.yml)\nruff check/format, mypy, pytest,\neslint, tsc, Playwright, TF validate/test,\nsecurity_scan.py, Trivy + CycloneDX SBOM"]
    CI -->|Protected PR Review + Merge| Main["main Branch"]
    Main -->|Auto Trigger / Dispatch| Rel["Release Pipeline (release-pipeline.yml)"]
    Rel -->|Single Build| ECR["Build once -> Trivy Gate\nSBOM Export -> Push SHA Digest\nCosign OIDC Sign"]
    ECR -->|OIDC Dev Role| DevECS["Dev ECS Deploy\nscripts/release_worker.py"]
    DevECS -->|scripts/smoke_test.py\nWake-if-zero + JPEG/EXIF Verify| Gate{"Smoke Test\nPassed?"}
    Gate -->|No| RB["Automated Rollback B\nRestore Previous Healthy Revision\nRe-verify Smoke Test"]
    Gate -->|Yes| EnvGate["GitHub Environment\n'production' Manual Approval"]
    EnvGate -->|Promote Identical @sha256| ProdECS["Prod ECS Deploy\n+ Smoke Verify + JSON Evidence Artifact"]
```

---

## 4. AWS Well-Architected Framework Mapping (6 Pillars)

| Pillar | Concrete PixelFlow 2.0 Implementation & Evidence |
| :--- | :--- |
| **1. Operational Excellence** | IaC modularized across 4 Terraform roots (`terraform/`, `infra/{site,state,submission}`) + `dev`/`prod` `.tfvars` profiles; single-build OIDC CI/CD (`ci.yml`, `release-pipeline.yml`, `deploy.yml`, `site.yml`); automated functional smoke testing (`scripts/smoke_test.py`) + Rollback B; CloudWatch 11-widget dashboard, 10 alarms, log metric filters, and 16-section Knowledge Base PDF. |
| **2. Security** | Zero hardcoded credentials (`AWS_EC2_METADATA_DISABLED=true`, `scripts/security_scan.py` gate); GitHub OIDC pinned to `job_workflow_ref` commit SHA + runtime `scripts/session_policy.py`; Cognito OAuth2 PKCE + JWT authorizer + per-owner SHA-256 hash isolation; `OPERATOR_GROUP` RBAC support; optional KMS CMK with rotation (`terraform/kms.tf`) + PrivateLink `ISOLATED` VPC endpoints (`terraform/network.tf`); non-root `UID 10001`, read-only rootfs, `DROP ALL` Linux capabilities, Trivy CVE blocking + CycloneDX SBOM + Cosign signing; `16M px` decompression-bomb & EXIF metadata stripping. |
| **3. Reliability** | SQS Standard + 14-day DLQ (`maxReceiveCount = 3`); DynamoDB `claimToken` lease fencing + `Heartbeat` (`20s` visibility + lease renewal) + ECS task scale-in protection; crash-recovery via conditional S3 writes (`IfNoneMatch="*"`, `ChecksumSHA256`) & per-variant reuse (`variant_reused`); automated environment-agnostic DLQ observer (`backend/observer.py`) that archives payloads to S3, classifies `PERMANENT` vs `OPERATIONAL` failures, alerts via SNS, and permits bounded (`<= 3`) manual retries (`POST /failures/{imageId}/retry`); multi-AZ subnets & `deployment_circuit_breaker`. |
| **4. Performance Efficiency** | Direct browser-to-S3 presigned `PUT` uploads bypass API Gateway & Lambda payload bottlenecks; `API_CONCURRENCY=4` + `PUT_CONCURRENCY=8` client throttling respects AWS Lambda concurrency quotas; single decode -> multi-variant rendering avoids redundant JPEG/PNG/WebP decompression; `backlog_per_worker` metric math and `>= 20` step-scaling (`+1/+2/+4`, `30s` cooldown) match Fargate count to queue pressure (`4.89x` measured warm speedup at `5` tasks). |
| **5. Cost Optimization** | Zero NAT Gateways (`ECONOMY` uses public egress w/ empty ingress; `ISOLATED` uses free Gateway Endpoints for S3/DynamoDB); `AUTO_ZERO` (`min_capacity = 0`) eliminates `$9.10/mo` idle baseline compute (`99.6%` idle compute reduction) paired with `wake_zero` auto-wake; `MIXED_SPOT` (`FARGATE_SPOT` 3:1 weight on burst tasks above 1 base On-Demand) trims burst compute `~70%`; S3 object expiration + ECR retention lifecycles (`15` images) + S3 Bucket Keys; `$5/mo` AWS Budget at `80%`/`100%`. |
| **6. Sustainability** | Single-pass Pillow decode generates multiple target resolutions (`150/400/800`) and modern WebP derivatives (high byte reduction per image); `AUTO_ZERO` eliminates idle container compute completely during zero-queue hours; S3 lifecycle rules expire stale raw uploads and temporary artifacts instead of retaining cold storage indefinitely. |

---

## 5. Architecture Decision Records (13 ADRs)

| ADR | Title | Decision & Trade-off | Alternatives Rejected |
| :--- | :--- | :--- | :--- |
| **ADR-01** | Direct Presigned S3 Uploads | Browsers upload binary objects straight to private S3 via 300s SHA-256-bound presigned `PUT`s (`If-None-Match: *`). Prevents Lambda/API GW `10 MiB` memory & timeout saturation. | Proxying binary bytes through API Gateway/Lambda (`6–10 MiB` cap, high Lambda GB-s cost). |
| **ADR-02** | SQS Decoupling + DLQ Retention | S3 triggers SQS Standard (`Visibility=120s`, `Wait=20s`), sending exhausted poison pills (`maxReceiveCount=3`) to a retained 14-day DLQ rather than deleting failures. | Direct Lambda event triggers (unbounded burst concurrency, mixed retry semantics). |
| **ADR-03** | ECS Fargate Workers over Lambda Processing | Image decoding (`<= 16M px` -> 96 MiB RAM + C `libwebp`/`libjpeg-turbo`) runs on isolated non-root Fargate containers (`0.25–0.5 vCPU`) with scale-in protection. | Processing large images inside Lambda functions (ephemeral limits, cold C extension overhead). |
| **ADR-04** | Fenced DynamoDB Lease Tokens & Heartbeats | Workers claim jobs with an atomic `UpdateItem` issuing an expiring UUID `leaseToken`, extended alongside SQS visibility by `Heartbeat`. Zombies cannot overwrite newer claims. | Optimistic updates without tokens (vulnerable to split-brain overwrites after worker stalls). |
| **ADR-05** | Conditional S3 Variant Writes & Crash Recovery | Output variants write with `IfNoneMatch="*"` and `ChecksumSHA256`. On HTTP `412`, `head_object` verifies byte-identical content so crashed partial batches resume idempotently. | Blind S3 overwrites (risk corrupting or racing concurrent tasks). |
| **ADR-06** | Dual VPC Profile (`ECONOMY` vs. `ISOLATED`) | `networking_profile` switches between `$0/mo` zero-ingress public subnets (`economy` default) and PrivateLink zero-public-IP subnets with 6 VPC endpoints (`isolated` prod). | Mandatory NAT Gateway (`~$35+/mo` unnecessary idle charge in student demo). |
| **ADR-07** | GitHub OIDC + Pinned `job_workflow_ref` + STS Session Policies | Zero static AWS keys. Roles require exact repo/owner IDs, protected `main`, environment gate, commit-pinned `job_workflow_ref`, and per-revision runtime STS policy (`session_policy.py`). | Long-lived IAM user keys in GitHub Secrets or wildcard OIDC trust subjects. |
| **ADR-08** | Single-Build Immutable `@sha256` Digest Promotion | CI/CD builds the Docker image once, scans with Trivy, exports CycloneDX SBOM, signs with Cosign, verifies in `dev` via `smoke_test.py`, and promotes the exact `@sha256` digest to `prod`. | Rebuilding separately for production (breaks artifact immutability). |
| **ADR-09** | Functional Smoke Test + Automated Rollback B | Releases run end-to-end JPEG + EXIF-strip verification (`scripts/smoke_test.py`) with `--scale-if-zero` wake/restore; any functional failure rolls back ECS and re-verifies the prior revision. | Health-check-only deploys (`RUNNING` task with broken S3/DynamoDB wiring). |
| **ADR-10** | Configurable Scaling (`queue_depth` vs `backlog_per_worker`) & `AUTO_ZERO` | Supports conservative `min=1` warm (`auto`), cost-free idle `min=0` (`auto_zero` with metric-math `wake_zero` alarm), and CloudWatch `backlog_per_worker` step scaling without competing controllers. | Always-on fixed 5 tasks (expensive idle) or multiple unsynchronized alarms triggering the same policy. |
| **ADR-11** | Non-Deleting DLQ Archive & Classified Controlled Retry | Automated reconciler archives SQS payloads to S3 (`dlq-archive/`), marks unfinished jobs `FAILED` (`PERMANENT` vs `OPERATIONAL`), alerts via SNS, and permits `<= 3` operator retries only on operational errors. | Deleting DLQ messages automatically or allowing users to retry corrupt `INVALID_IMAGE` payloads. |
| **ADR-12** | Multi-Variant Single-Decode Pipeline | One verified decode produces configurable `JPEG`/`PNG`/`WEBP` outputs across custom sizes (`150/400/800`) and `contain`/`crop` modes while preserving 100% legacy `300px` single-JPEG compatibility. | Re-downloading and decoding source images separately per target size/format. |
| **ADR-13** | Optional `FARGATE_SPOT` Burst & Budget Protections | `capacity_profile = "mixed_spot"` keeps base `1` task on `FARGATE` On-Demand while shifting burst tasks (`3:1` weight) to `FARGATE_SPOT`, bounded by ECR/S3 lifecycles and a `$5/mo` AWS Budget. | Pure Spot on base `1` (risks total capacity interruption during steady traffic). |
