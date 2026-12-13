# Phase 4 · Job metadata and fault tolerance

[Live worker log](evidence/phase-4-live.txt) · [Five saved records](evidence/phase-4-batch.json) · [Cleanup checks](evidence/phase-4-checks.txt) · [Local tests](evidence/phase-4-local-tests.txt)

The local worker now uses a DynamoDB item to answer three questions. Which upload is this? Who may finish it? What happened on the last attempt? S3 still holds image data, SQS handles delivery, and DynamoDB stores only metadata. No presigned URL or image bytes are stored there.

## Inspect the live evidence

Use PowerShell 7 from the repository root on the deployed machine. These commands read the existing batch and do not upload any more images.

```powershell
$python = '.\.venv\Scripts\python.exe'
$expected = Read-Host 'Enter the intended 12-digit AWS account ID'
. .\terraform\session.ps1 -ProfileName default -ExpectedAccount $expected
. .\terraform\worker-env.ps1
$batch = 'phase4-10f20bbb1ca44aecae260f8ab68d8280'
& $python -c "from worker.worker import Worker; import sys; jobs=Worker.from_env().jobs; [print(r['filename'], r['status'], r['attempts'], r.get('errorCode','-')) for r in jobs.batch(sys.argv[1])]" $batch
```

In the AWS console, select Mumbai, then DynamoDB → Tables → `pixelflow-dev-jobs` → Explore table items. Query `batchId-index` using the batch value above. Order may vary. The [saved JSON](evidence/phase-4-batch.json) is an offline copy of selected fields from the real query.

| Filename | State | Claims | What it demonstrates |
| --- | --- | ---: | --- |
| valid.jpeg | COMPLETED | 1 | A captured event replay left the job and JPEG unchanged. |
| race.webp | COMPLETED | 1 | Two worker processes received events for the same key. Only one acquired the claim. |
| crash.png | COMPLETED | 2 | The first worker died after uploading. Its replacement verified the existing JPEG and committed the job. |
| mixed.jpeg | COMPLETED | 1 | A valid file completed while its corrupted sibling retried. |
| corrupt.jpg | FAILED | 3 | The DLQ reconciler preserved the original validation error and recorded terminal failure. |

The five source objects and four generated thumbnails were deliberately removed after verification. The sample records refer to those historical keys. Use a fresh upload with the [worker demonstration](worker.md#demonstrate-one-upload) to show a downloadable thumbnail. The main queue is empty. One sample message remains in the DLQ until retention expires. The [Standard queue retention rule](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-dead-letter-queues.html) counts from original enqueue time.

## State transitions

```mermaid
stateDiagram-v2
    [*] --> PENDING: Register upload
    PENDING --> PROCESSING: Acquire claim
    PROCESSING --> PROCESSING: Replace expired claim
    PROCESSING --> RETRYING: Record processing failure
    RETRYING --> PROCESSING: Receive again
    PROCESSING --> COMPLETED: JPEG verified and claim valid
    RETRYING --> FAILED: Reconciler observes DLQ
    PROCESSING --> FAILED: DLQ observed after lease expiry
    PENDING --> FAILED: DLQ observed without a claim
```

1. **Identity.** Write originals under `uploads/<unique-batch-id>/<unique-filename>`. Use an opaque batch ID and a new key for every new image. The SHA-256 of the decoded UTF-8 key is `imageId` and gives the destination `thumbnails/<imageId>.jpg`. A nonstandard key gets a single-image batch. Reusing a key with a changed ETag is rejected. The current project uses one input bucket per table.
2. **Register.** [JobStore](../worker/database.py) inserts a PENDING item only when absent. This supports direct S3 uploads. `createdAt` is registration time and `uploadedAt` comes from the S3 event. AWS and local clocks can differ slightly. Use measured `processingTimeMs` for conversion latency.
3. **Claim.** A conditional update permits a PENDING or RETRYING job, or PROCESSING with an expired lease. It increments `attempts`, records the worker and SQS receive count, and sets a fresh token and expiration. `attempts` counts acquired claims. `sqsReceiveCount` records the transport count on the most recent successful claim. A duplicate may increase one without increasing the other.
4. **Protect active work.** The [heartbeat](../worker/heartbeat.py) runs every third of the lease. With the deployed 120-second visibility and default 60-second lease, it renews every 20 seconds. It extends visibility on the active SQS receipt and renews the DynamoDB claim. Set `LEASE_SECONDS` between 3 and one second below the actual queue visibility. Lease expiry uses epoch seconds and conditional writes. It does not delete job records.
5. **Write and commit.** A fresh ownership check precedes the conditional S3 PUT. If an earlier attempt already created the JPEG, its SHA-256 checksum and content type must match. A conflict stays unacknowledged. Completion or failure updates require the current unexpired token. They remove the token and lease. Only a committed success, a previously completed job or a valid S3 test event is safe to acknowledge. Every record on a receipt must be safe first.
6. **Recover.** A busy claim leaves the duplicate unacknowledged. A failed download, transform or write records RETRYING where the current claim permits it. A broken database connection leaves work for redelivery. After a crash the replacement can acquire the expired claim. S3 and DynamoDB remain separate operations. This design tolerates duplicate delivery without promising exactly-once execution.

See [DynamoDB conditional writes](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/Expressions.ConditionExpressions.html), [S3 conditional writes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html) and [SQS visibility changes](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/APIReference/API_ChangeMessageVisibility.html).

## Run the processes

With the configured shell above, run `& $python -m worker.worker` to consume the main queue. Use a separate configured shell for the [DLQ reconciler](../worker/reconcile.py). No process is installed or left running automatically.

```powershell
# Inspect currently visible DLQ messages, then exit on an empty poll
& $python -m worker.reconcile

# Alternatively, keep watching until Ctrl+C
& $python -m worker.reconcile --watch
```

AWS moves exhausted messages to the DLQ. The reconciler must run to update DynamoDB. It checks the configured redrive destination and parses the real S3 records. It preserves completed results, live claims and already failed rows. An expired or unfinished job can become FAILED with `failedAt`, `dlqMessageId` and the last error. A live claim skipped during reconciliation can be checked on a later pass. Malformed events without an identifiable image stay available for investigation.

The reconciler leaves receipts undeleted. Normal observation hides a DLQ message for five minutes. If the console appears empty, check in-flight counts and wait for visibility to return. Watch mode can read the same message again, so stop it when the demonstration ends. A FAILED job requires a new unique upload for a fresh attempt under this policy.

## Reproduce the verification

```powershell
& $python -m pip install -r requirements-dev.txt
& $python -m pytest tests/unit/test_metadata.py -v -W error
& $python -m pytest tests/unit -q -W error
terraform -chdir=terraform fmt -check -recursive
terraform -chdir=terraform validate
terraform -chdir=terraform test
```

Expect 13 metadata tests, 89 total Python tests and eight Terraform mock runs. Moto emulates DynamoDB locally for conditional expressions. It is a development-only dependency. Tests cover stolen and expired claims, stale writers, retries, partial messages, S3 checksum conflicts, failed commits, heartbeat and retained DLQ messages.

To repeat the [live DLQ and lease recovery test](../tests/integration/dlq_lease_recovery.py), stop both processes first. Use the idle development stack, empty project buckets, empty main queue and default image settings. The test targets its own prefix and skips earlier DLQ fixtures. It can temporarily hide an earlier message while inspecting its key. Each run retains a fresh batch and one additional failure.

```powershell
& $python -u -m tests.integration.dlq_lease_recovery --run-live
$LASTEXITCODE
```

Expect exit 0, five distinct rows, four successful JPEGs, one terminal failure and cleanup of only the test objects. The script submits six original PUTs across five keys, including one identical repeat. It also replays a captured record directly through the worker. The competing processes use two real S3 notifications. Expected ERROR lines for the losing claim and the three deliberate validation failures appear in the live log.

The test uses a six-second lease and short per-receipt visibility overrides. It pauses the owner past the first receipt's 12-second window to prove renewal, kills a different process after S3 PUT to prove recovery, and uses four-second receives for the bad fixture. The deployed queue stays at 120 seconds. The live run verified retention by observing the same DLQ event twice. This is a functional test with local processes, not an ECS deployment or load benchmark.

## Infrastructure and access

[Terraform](../terraform/dynamodb.tf) creates one on-demand table with a string partition key `imageId`. The `batchId-index` global secondary index projects all metadata for a paginated batch query. An individual job read can use strong consistency. [Secondary index reads](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/GSI.html) can lag, so batch verification retries briefly. The 17 managed Terraform entries include the original 16. See the [plan](evidence/phase-4-plan.txt), [apply](evidence/phase-4-apply.txt), [mock checks](evidence/phase-4-terraform-tests.txt) and [drift result](evidence/phase-4-drift.txt).

- The worker needs STS identity verification, SQS GetQueueAttributes, ReceiveMessage, ChangeMessageVisibility and DeleteMessage on the source, S3 GetObject on originals, PutObject and GetObject for checksum verification on thumbnails, and DynamoDB PutItem, GetItem and UpdateItem on the table.
- The reconciler needs source queue attributes, ReceiveMessage on the DLQ and the table writes and reads. It does not require deleting DLQ messages. Batch inspection additionally needs DynamoDB Query on the index. Use the [infrastructure guide](infrastructure.md) for state and cleanup precautions.
- With [Mumbai on-demand pricing](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonDynamoDB/current/ap-south-1/index.json) checked 13 December 2026, one million write request units cost $0.71 and one million read request units cost $0.1425. Index writes and storage also count. The paid storage rate is $0.285 per GB-month beyond applicable allowances. Even 1,000 writes and 1,000 reads at these unit prices total about $0.00085. The small test including S3 and SQS was estimated below $0.01 before credits. Actual billing was not measured.
- Keep system clocks synchronized. A short lease, interrupted network or repeated heartbeats that fail can produce a retry. Check `renewal_failed`, `retry_update_failed` and `ack_failed` alongside the row. Never fix these by clearing the queue. SQS limits how long visibility can be extended on one receipt. Extremely long work needs a separate design.
