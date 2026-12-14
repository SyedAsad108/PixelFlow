# PixelFlow · Technical Viva Guide

This guide explains the engineering decisions, failure handling, AWS architecture, and measurements behind PixelFlow in concise language designed for live technical questioning.

---

## 1. Single Image End-to-End Lifecycle

1. **Client reservation (`POST /uploads/batch`)**: The browser validates file size (`<= 26,214,400` bytes / 25 MiB) and MIME/extension locally, computes SHA-256 in chunks, and sends descriptors (without image bytes) to API Gateway with a Cognito JWT and an `Idempotency-Key`. Lambda writes a `PENDING` DynamoDB record (`imageId = sha256(uploads/{batch}/{uuid})`), records a batch anchor, and returns a 5-minute presigned S3 `PUT` URL bound to `Content-Type`, byte length, `If-None-Match: *`, and `x-amz-checksum-sha256`.
2. **Direct binary transfer (`S3 PUT`)**: The browser uploads raw bytes directly to the private `pixelflow-dev-originals-*` S3 bucket over HTTPS—never passing image payloads through API Gateway or Lambda—and then confirms the transfer via `POST /batches/{batchId}` to set `uploadedAt`.
3. **Event notification (`S3 -> SQS`)**: S3 `ObjectCreated` delivers an event notification to `pixelflow-dev-jobs` SQS Standard queue. The thumbnails bucket has no event rules, preventing recursive loops.
4. **Long poll & fenced claim**: An ECS Fargate worker (`UID/GID 10001`, read-only root, 0.25 vCPU / 512 MiB) receives the message (`VisibilityTimeout = 120s`) and runs a conditional DynamoDB `UpdateItem` claim that increments `attempts` and issues a unique `leaseToken` expiring in 60 seconds.
5. **Heartbeat, decode & conditional output**: Every ~20 seconds while active, a background heartbeat extends both the DynamoDB lease and SQS message visibility. Pillow validates magic bytes, checks the 16-million-pixel cap before full decode, applies EXIF orientation, strips EXIF, composites transparency on white, resizes inside `300x300` keeping aspect ratio, and encodes an RGB JPEG (`quality=85`). The worker writes `thumbnails/{imageId}.jpg` to `pixelflow-dev-thumbnails-*` using `If-None-Match: *`.
6. **Commit & delete**: With its `leaseToken` still valid, the worker conditionally transitions the DynamoDB item to `COMPLETED` (recording dimensions, file sizes, and `processingTimeMs`) and only then calls `sqs:DeleteMessage`.
7. **Thumbnail retrieval (`GET /images/{imageId}/thumbnail`)**: After confirming owner match and `COMPLETED` status, the API returns a 2-minute presigned `GET` URL for the private thumbnail object.

---

## 2. Core Design & Viva Questions

### Q1. Why send S3 events to SQS instead of triggering workers directly?
Uploads arrive in unpredictable bursts (`100` to `10,000` images in seconds). Sending S3 notifications directly to compute risks dropping work or saturating downstream services. SQS decouples producers from consumers: S3 stores the bytes durably, SQS buffers lightweight pointers (`bucket`, `key`, `ETag`), and workers pull at a sustainable rate. If workers restart or scale up, messages remain safely in SQS up to retention (4 days).

### Q2. Why use ECS Fargate for image processing instead of AWS Lambda?
Image decoding and resizing allocate large uncompressed pixel buffers (a 16M-pixel RGB image plus rotation copies takes ~48–96 MiB in RAM) and use native C codecs (`libjpeg-turbo`, `libwebp`). Running long-polling workers on ECS Fargate provides predictable container isolation (non-root `10001:10001`, `DROP ALL` Linux capabilities, read-only root), zero per-image Lambda cold starts under continuous queues, controlled concurrency per vCPU, and easy Docker security scanning with Trivy. Meanwhile, Lambda *is* used in `backend/` where it excels: millisecond JSON metadata queries and presigned URL signing behind API Gateway.

### Q3. How does a worker claim a job in DynamoDB?
The worker executes a conditional `UpdateItem` in [worker/database.py](../worker/database.py) requiring:
- `attribute_exists(imageId)` and (`#s IN (PENDING, RETRYING)` OR (`#s = PROCESSING AND leaseUntil <= :now`))
When satisfied, DynamoDB atomically sets `status = PROCESSING`, increments `attempts`, and records `leaseToken` (a fresh UUID), `workerId`, `sqsReceiveCount`, and `leaseUntil = now + LEASE_SECONDS`. If another worker holds an unexpired lease, the conditional check raises `ConditionalCheckFailedException`, preventing concurrent work.

### Q4. How do lease tokens and fencing prevent stale workers from committing?
Every claim generates a distinct `leaseToken`. Both heartbeat renewals and terminal updates (`COMPLETED`, `RETRYING`) require `leaseToken = :token AND #s = PROCESSING` in DynamoDB `ConditionExpression`. If Worker A pauses (network stall, GC, container freeze) past `leaseUntil`, Worker B legitimately acquires an expired lease and receives a new token. If Worker A wakes up and attempts to commit or extend, DynamoDB rejects it immediately—fencing off the zombie writer.

### Q5. How do heartbeats and SQS visibility timeout renewal work?
For large 25 MiB / 16M-pixel inputs, conversion or network I/O might take longer than normal if throttled. [worker/heartbeat.py](../worker/heartbeat.py) runs a periodic timer every `lease_seconds / 3` (~20s when `LEASE_SECONDS=60`, `VisibilityTimeout=120s`) to conditionally renew `leaseUntil` in DynamoDB AND extend SQS `ChangeMessageVisibility` on the receipt handle. If the lease was lost, heartbeating stops so the worker fails closed before touching final state.

### Q6. How does idempotency protect against duplicate requests and events?
- **API reservation idempotency**: Clients pass an `Idempotency-Key`. `POST /uploads/batch` writes `request:<sha256>` alongside the jobs in a single `TransactWriteItems` call, storing a request payload `fingerprint`. Replaying the same key and payload returns the original batch (`200`); changing files with the same key returns `409 Conflict`.
- **Worker processing idempotency**: `imageId = sha256(originalKey)`. Before re-encoding on duplicate SQS deliveries, the worker checks if the job is already `COMPLETED`; if the stored thumbnail exists with matching SHA-256 checksum and type, the worker preserves original timestamps/attempt counts and deletes the duplicate SQS message safely.

### Q7. How do deterministic output keys and conditional S3 writes work?
Output keys are strictly derived as `thumbnails/{sha256(originalKey)}.jpg`. When uploading a thumbnail, the worker sends `IfNoneMatch="*"` (`Condition` fails with HTTP `412 PreconditionFailed` if the key already exists). On `412`, the worker verifies the existing object's SHA-256 and `Content-Type` rather than blindly overwriting or discarding work—so crash-after-upload recovery finishes cleanly without corrupted partial writes.

### Q8. What happens if a worker crashes halfway through processing?
The crashed worker never calls `sqs:DeleteMessage`. Once `leaseUntil` (60s) and SQS `VisibilityTimeout` (120s) elapse, SQS redelivers the message to a surviving (or ECS-replaced) task. That task sees the expired lease, acquires a new claim token (`attempts += 1`), either finishes creating the thumbnail or verifies the already-stored S3 object (on crash-after-S3-PUT), commits `COMPLETED`, and deletes the SQS receipt.

### Q9. How do corrupt files reach the Dead-Letter Queue (DLQ)?
If a file triggers `INVALID_IMAGE`, `PIXEL_LIMIT`, `BYTE_LIMIT`, `UNSUPPORTED_FORMAT`, or `EMPTY_IMAGE`, [worker/worker.py](../worker/worker.py) records `RETRYING` (on early attempts) and deliberately leaves the SQS receipt unacknowledged. After `maxReceiveCount = 3` receives without deletion, SQS moves the message natively to `pixelflow-dev-dlq` (14-day retention). [worker/reconcile.py](../worker/reconcile.py) inspects DLQ entries safely (without deleting messages!) to update DynamoDB rows to `FAILED` with `dlqMessageId` and `errorCode`.

### Q10. How does ECS autoscaling respond to queue depth—and why does it lag short bursts?
[CloudWatch alarm `pixelflow-dev-backlog`](../terraform/cloudwatch.tf) evaluates `AWS/SQS ApproximateNumberOfMessagesVisible` (`period=60s`, `evaluation_periods=1`, `datapoints_to_alarm=1`, `Maximum`, threshold `>= 20`). Application Auto Scaling step policy adds `+1` (`20..99`), `+2` (`100..299`), or `+4` (`>= 300`) tasks up to `max=5` (`30s` cooldown). Scale-in remains conservative: `waiting + inFlight == 0` for `3 x 60s` consecutive periods (`-1` task down to `min=1`, `60s` cooldown), with ECS task protection (`worker/protection.py`) shielding active mid-burst workers.
In archived benchmark `LT-04` (1,000 images burst under the earlier `>= 51` rule): SQS metric publication + 60s alarm evaluation + ~19s Fargate pull meant scale-out occurred at `163.75s` and extra tasks became ready at `182.47s`, leaving only `~12s` of drain (`194.41s` vs `234.16s` baseline = `1.20x`). Under the updated `>= 20` rule, controlled sustained waves (`W1`–`W3`, `1,970` `3600x2400` JPEGs) demonstrated `1 -> 2` (`Max = 43.0`), `2 -> 3` (`Max = 33.0`), and `3 -> 5` (`Max = 267.0`), with `~126s` CloudWatch SQS evaluation lag and `~21–37s` Fargate boot latency.

### Q11. How does OIDC authentication work in GitHub Actions?
No long-lived `AWS_ACCESS_KEY_ID` or `AWS_SECRET_ACCESS_KEY` exists anywhere in GitHub Secrets. Deployment jobs (`id-token: write`, protected `main` branch, `worker-production` environment) receive a signed GitHub OIDC JWT. AWS IAM roles (`pixelflow-dev-site-publish`, `pixelflow-dev-worker-{publish,register,deploy}`) trust `token.actions.githubusercontent.com` conditioned strictly on `aud=sts.amazonaws.com`, exact repository ID, owner ID, `refs/heads/main`, `worker-production` environment, and pinned workflow commit SHA (`job_workflow_ref`). Worker releases also layer a runtime inline STS session policy (`scripts/session_policy.py`) restricting permissions to the single approved revision/digest.

### Q12. How does Terraform manage infrastructure—and what is its current state posture?
Infrastructure is modularized across `terraform/` (VPC subnets, S3 private buckets, SQS/DLQ, DynamoDB, ECR, ECS Fargate, CloudWatch, Application Auto Scaling, API Gateway v2, Lambda, Cognito, Budgets), `infra/submission/` (S3 website bucket policy + site OIDC publisher), `infra/site/` (CloudFront OAC module blocked on AWS account verification), and `infra/state/` (encrypted/versioned S3 state bucket template). All roots run schema validation and mocked `terraform test` checks in CI. Currently state is stored locally with remote S3 migration planned cleanly under explicit approval.

### Q13. How should benchmark results and limitations be interpreted?
Single-trial benchmarks (`LT-01..LT-08`) show real per-worker throughput (`~4.3–4.4 img/s` on `0.25 vCPU`, `P95 conversion ~124 ms`), clean `5x` throughput scaling once warm (`20.87 img/s`, `47.93 s` for 1,000 images in `LT-05`), and why short bursts under `worker_mode=auto` reflect alarm/cold-start latency (`160–185 s`) more than worker resize CPU speed. Repeated runs quantify variance across runs and separate upload time from queue wait time and worker drain rate.
