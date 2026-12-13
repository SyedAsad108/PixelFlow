# Phase 8A · Local image API

The [Phase 8C update](phase-8c.md) raised the byte limit to 25 MiB. Use `python scripts/package_api.py` to include the shared worker/errors.py dependency in the Lambda ZIP. The earlier test counts below are the Phase 8A baseline.

**13 December 2026 · Python 3.12 · HTTP API v2 Lambda handler**  
[OpenAPI 3.1](../backend/openapi.yaml) · [Handler](../backend/api.py) · [Isolated tests](../tests/api/) · [Fresh environment results](evidence/phase-8a-local.txt)

The API has ten executable routes. Its local test harness invokes the Lambda adapter with API Gateway events. There is no hosted endpoint, deployed identity provider, live owner index or browser application in this phase. The API never receives image bytes. The worker code, image and Terraform configuration are unchanged.

## Reproduce locally

Run in PowerShell from the pixelflow directory, using a Python 3.12 virtual environment. Dependency installation needs a package index or cache. The tests require no AWS credentials, ports, Terraform, ECR or running workers.

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install -r requirements-dev.txt
& $python -m pip check
& $python -m pytest tests/api -v --tb=short -W error
& $python -m pytest tests/api tests/unit -q -W error
& $python scripts/audit_evidence.py
ruff check --no-cache backend tests worker scripts load-testing
```

Use `py -3.12 -m venv .venv` first on a new checkout. Ruff is a separate development tool. The audit used Ruff 0.15.19. Expect 48 API tests and 149 combined, no lint errors and 7,110 preserved historical identities. Run `& $python -m pytest tests/api/test_journey.py -k reservation_to_worker -v -W error` to focus on a single complete local path.

The tests use a temporary Moto database, private test buckets, simulated delivery, a controlled signing clock and fake authorizer context. They block Botocore's external HTTP transport. The journey uses actual image bytes, Pillow, worker code and conditional database operations. The S3 PUT and retrieval use the test SDK directly. Separate tests inspect SigV4 parameters, expiry and changed signatures for changed bytes, size and content type. Only a live restricted browser trial can confirm that a browser supplies the signed headers and S3 enforces them.

## Client sequence

1. Sign in through the future identity provider. Obtain a short-lived access token with the required scope. Check GET /health. Only offer new uploads while admission is open.
2. Hash the original file bytes with SHA-256. Send the lowercase hexadecimal digest, file name, byte count and matching type. Use a new random Idempotency-Key for each logical request. Reuse it after a lost response. Keys accept 16–80 ASCII letters, digits, underscores or hyphens.
3. Persist the returned image and batch IDs for polling. Treat the URLs like bearer credentials. Keep them out of logs, local storage, analytics and screenshots.
4. Send the original File as the body of an HTTPS PUT to the returned upload URL, with exactly the supplied headers. The browser sets Content-Length from the File. Check its size against contentLength beforehand. Do not send a multipart body, API token or cookies to S3. Transfer progress measures bytes sent. Successful transfer still leaves processing pending.
5. Poll the base job with backoff, pause on hidden tabs and stop at terminal state. Reconstruct the gallery from the owned index after refresh. Keep a newer terminal detail when an older gallery page arrives.
6. For a completed job request the download URL. On link expiry obtain a fresh URL once. Handle missing output separately. Retry a lost PUT only after checking status. A conditional rejection can mean the first attempt already stored the object.

### Request example

Send POST /images/upload-url with Content-Type application/json, an access token and a fresh Idempotency-Key. This example uses the fixture bytes `abc` to illustrate a syntactically valid request that the decoder will correctly reject. Calculate size and SHA-256 from the actual photo for a successful run.

```json
{
  "filename": "fixture.jpg",
  "contentType": "image/jpeg",
  "size": 3,
  "sha256": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
}
```

| Route | Contract |
| --- | --- |
| POST /images/upload-url or POST /uploads | Same handler. 201 for a reservation, 200 for matching replay, 409 for changed content under the same key. Return imageId, batchId, status and upload. The latter contains url, headers, contentLength and expiresAt or is null when closed or already claimed. |
| POST /uploads/batch | Send files as an array of 1–25 descriptors. Omit batchId for a new batch. Append using the returned batchId and a new request key. Return items in input order. A batch holds at most 1,000 jobs. |
| GET /images | Newest first by created timestamp with a unique ID tie-breaker. Default 20, limit 1–50. Treat nextCursor as opaque and URL-encode it. |
| GET /images/{imageId} | Consistent base read of allowlisted fields. Returns 404 for unknown, legacy ownerless or other users' rows. |
| GET /images/{imageId}/thumbnail | Completion, deterministic key, configured bucket and object check before signing. 409 until ready, 410 for confirmed missing output, 503 for storage access errors. |
| GET /batches/{batchId} | Verify batch ownership before querying the batch index. Return total, counts, notIndexed and completionPercent. Terminal progress counts successes and failures. Read counts separately to assess success. |
| GET /failures | Owned FAILED and UPLOAD_FAILED rows with safe codes. Follow nextCursor through empty pages because filtering follows the read limit. |
| GET /health | Authenticated. Returns API status and admission open, suspended or unavailable. This checks the admission flag and ECS capacity. It does not claim worker liveness or end-to-end health. |
| GET /metrics | Separate operator scope. Direct queue depths, ECS desired/running/pending and 30 minutes of minute-level historical metrics. Missing, partial or stale samples are explicitly labelled. |

For application errors read the code field. Reject invalid input before writing. The API uses 401 for missing identity, 403 for missing scope, 413 for excessive size, 415 for the wrong request media type and 429 for daily quota. A 429 includes seconds until the next UTC day. Avoid tight loops on 503. API Gateway and S3 can return their own error formats.

## Integrity and access

- [JWT context](../backend/contracts.py) requires a matching issuer, audience or client ID, unexpired subject and route-specific scope. The future [API Gateway JWT authorizer](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-jwt-authorizer.html) must verify the token signature and claims. Grant invocation only to the intended Gateway routes. An untrusted principal with direct Lambda invoke access could fabricate context. There is no local authentication bypass in the adapter.
- [Reservation transaction](../backend/jobs.py) writes one owner-scoped idempotency record, one UTC daily counter, a new or updated batch anchor and up to 25 jobs using [DynamoDB transactions](https://docs.aws.amazon.com/amazondynamodb/latest/APIReference/API_TransactWriteItems.html). Failed conditions roll back the entire chunk. If a response is lost, a repeated key resolves to the same job IDs. Pending URL renewals also spend quota. A quota block can delay renewal. Never generate replacement IDs automatically after a timeout.
- Only server-generated random object names appear under uploads/{batch}/{random}. The exact key is hashed using [the existing worker helper](../worker/storage_service.py). File names are display metadata. The owner hash uses issuer and subject. Strong reads authorize details and batch anchors. Jobs accept 1–26,214,400 bytes of JPEG, PNG or WebP with matching extension. MIME declarations cannot prove validity. The worker inspects actual bytes and decoded dimensions.
- [S3 signing](../backend/signing.py) binds length, MIME type, SHA-256 checksum and [conditional creation](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html). PUT validity is at most five minutes within a one-hour reservation window. Download validity is two minutes. [Presigned URLs](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html) can expire sooner with temporary credentials. Keep input objects until the upload capability has expired, since deletion could make another first write possible.
- A closed upload window is distinct from a processing failure. PENDING detail and gallery rows expose uploadWindowClosed. A delayed event may still complete the job. A later observer must verify object absence and outstanding events before expiring abandoned rows. The current DLQ reconciler remains operator-driven.
- [Monitoring](../backend/monitoring.py) reports failed attempts separately from job completion. Recent historical task counts are sampled values. They do not substitute for a policy action history. The status of each series uses a five-minute freshness threshold. Raw service errors, tokens, metadata keys and receipt handles stay out of application error responses.

## Requirements before deployment

These are design inputs for the later Terraform plan. Nothing here provisions infrastructure.

| Boundary | Required configuration and verification |
| --- | --- |
| Packaging | Handler backend.api.handler. Include backend/, worker/__init__.py, config.py, database.py, queue_service.py and storage_service.py under worker/, and [pinned boto3](../backend/requirements.txt) with its dependencies. No Pillow import is required by the API. Verify the packaged handler separately. |
| Gateway and identity | Replace the OpenAPI placeholder issuer. Set JWT_ISSUER and JWT_AUDIENCE for one approved client. Require pixelflow/images on ordinary routes and pixelflow/metrics only for operators. Enforce origin-specific CORS, route throttles (50 req/s rate, 100 burst), bounded enrollment, 60-minute access/ID tokens, 2-day refresh tokens with revocation, and invocation permissions. |
| Data | DYNAMODB_TABLE, INPUT_BUCKET and OUTPUT_BUCKET. Preserve imageId and batchId-index. Add sparse owner-created-index with ownerId hash, createdOrder range and projected metadata. Anchor, quota and idempotency records lack index keys. Agree retention, expiry for quota rows via expiresAt, and reconciliation of abandoned uploads before opening access. |
| Signing | CURSOR_PARAMETER references an SSM SecureString containing at least 32 unpredictable bytes. Permit reads of that single parameter and any necessary scoped decrypt grant. Signed cursors bind user, route and last key for 15 minutes. Changing the secret requires refreshing cached Lambda instances. |
| Telemetry | AWS_REGION, QUEUE_URL, DLQ_URL, ECS_CLUSTER, ECS_SERVICE and ENVIRONMENT. Allow GetQueueAttributes on the named queues, DescribeServices on the service and GetMetricData for monitoring. Review a separate operator function role before production. |
| Runtime IAM | Scope input PutObject to uploads/, output GetObject to thumbnails/ and DB operations to GetItem, Query, PutItem and UpdateItem on the table or required indexes. A missing object can yield access denied without appropriate list permission. Test 403 versus 404 explicitly before granting any additional permissions. |
| Cost | ALLOW_UPLOADS defaults off. `demo_disable_daily_upload_quota` defaults to `true` in `dev` and `demo` (`DAILY_UPLOAD_LIMIT = "0"`) so multiple demonstration batches can run without a daily upload count limit; set `demo_disable_daily_upload_quota = false` to enforce 100 signed file grants per owner per UTC day (including renewals). Gateway throttling, batch limits, worker admission and budget alerts still apply. |
| Browser proof | Test exact allowed origins, PUT preflight for Content-Type, If-None-Match and x-amz-checksum-sha256, GET response access, wrong checksum, altered length, reused key, expired credentials, refresh, ownership and real JPEG download. A browser sets Content-Length automatically. Never claim live enforcement from the local SDK tests. |

The next local milestone is [Phase 8B](remediation-plan.md), using these response shapes in React fixtures. AWS deployment, load testing and cleanup remain separate decisions.
