# Phase 3 · Local AWS worker

[Live verification](evidence/phase-3-live.txt) · [Offline tests](evidence/phase-3-local-tests.txt) · [Resource checks](evidence/phase-3-cleanup.txt) · [Infrastructure](infrastructure.md)

The consumer runs on a developer machine. S3 publishes an event when an original is created. The consumer long-polls SQS, claims the job in DynamoDB, retrieves the original, makes a JPEG and saves it in the private output bucket. It commits the result before deleting the message. The current worker requires the [Phase 4 table and permissions](metadata.md).

## Run the worker

For a local run, leave the [ECS service](containers.md) at zero tasks. A local process and a running ECS task can receive each other's demonstration events.

Start in the `pixelflow` repository in PowerShell 7. Use the existing development machine and its private Terraform state. On a fresh machine, read [the state instructions](infrastructure.md#open-the-existing-environment) first.

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install -r requirements-dev.txt
& $python -m pip check
$expected = Read-Host 'Enter the intended 12-digit AWS account ID'
. .\terraform\session.ps1 -ProfileName default -ExpectedAccount $expected
. .\terraform\worker-env.ps1
& $python -m worker.worker
```

The first helper verifies STS identity and initializes the existing backend. The second reads `AWS_REGION`, `QUEUE_URL`, `INPUT_BUCKET` and `OUTPUT_BUCKET` from Terraform outputs. Boto3 uses the selected AWS profile. There is no credential file in the repository. Use a dedicated terminal and stop on a failed setup command. The worker checks the regional queue URL against the caller account and requests both S3 operations with the expected bucket owner.

Expect a JSON `worker_started` line. An idle worker can be quiet for a long time. Press Ctrl+C to stop after the active poll or message finishes. The normal long poll waits up to 20 seconds. Stop the worker when finished because empty polls can also incur requests.

| Command from repository root | Behavior |
| --- | --- |
| `& $python -m worker INPUT OUTPUT.jpg` | Phase 1 local file processing, no AWS calls |
| `& $python -m worker.worker` | Continuous AWS consumer until interrupted or repeated polling failure |
| `& $python -m worker.worker --once` | One poll and at most one message, useful for a single upload |
| `& $python -m worker.worker --drain` | Stop after an empty five-second poll. Invisible messages can still return later. |

A clean run exits 0. An empty poll can also exit 0, so check the successful logs and output. A run with failed messages exits 1 when stopped. Configuration or exhausted polling failures exit 2. Boto3 performs its SDK retries. The worker backs off across consecutive polling errors and stops after five failures.

## Demonstrate one upload

Stop any other worker first. Run the setup commands above through `worker-env.ps1`, omitting the continuous worker command. Use idle project queues. Run the following commands in the same shell.

```powershell
$id = [guid]::NewGuid().ToString()
$demo = "samples/aws-$id"
& $python load-testing/generate_images.py --count 1 --formats JPEG --output $demo
$key = "uploads/$id/original.jpg"
$outKey = & $python -c "import sys; from worker.storage_service import thumbnail_key; print(thumbnail_key(sys.argv[1]))" $key
aws s3 cp "$demo/image-00001.jpg" "s3://$env:INPUT_BUCKET/$key"
& $python -m worker.worker --once
aws s3 cp "s3://$env:OUTPUT_BUCKET/$outKey" "$demo/thumbnail.jpg"
& $python -c "from PIL import Image; import sys; im=Image.open(sys.argv[1]); im.load(); print(im.format, im.size)" "$demo/thumbnail.jpg"
```

Expect `thumbnail_written`, then `acknowledged` for the same message ID, then `JPEG (300, 225)` with defaults. If the poll ends before the notification arrives, run `--once` again. The thumbnail is a private object, so use authenticated access. After confirming the result, these two commands remove only that demonstration pair.

```powershell
aws s3 rm "s3://$env:INPUT_BUCKET/$key"
aws s3 rm "s3://$env:OUTPUT_BUCKET/$outKey"
```

## Code walkthrough for viva

1. [queue_service.py](../worker/queue_service.py) asks for one message and its approximate receive count. S3 encodes keys like form data. A space becomes `+` and a literal plus becomes `%2B`. Decode once with `unquote_plus`. A matching S3 test event has no object to process. Other malformed bodies, unknown buckets and unrelated operations stay unacknowledged.
2. [storage_service.py](../worker/storage_service.py) only reads the configured input bucket. It uses the event ETag as a conditional read when available and refuses oversized responses before reading the body. The body is closed even when validation fails. A stale event with a different current ETag fails safely.
3. [image_processor.py](../worker/image_processor.py) performs the Phase 1 validation, rotation, resizing and RGB JPEG conversion. The network code stays outside this module.
4. The destination is `thumbnails/<SHA-256 of decoded UTF-8 source key>.jpg`. This makes redelivery target the same key and avoids collisions between equal basenames in different directories. Use a unique input key for each original. Conditional claims and create-only S3 writes protect against conflicting results.
5. [worker.py](../worker/worker.py) validates all records before reading objects. If one validly structured record fails to process, the worker still attempts the others and leaves the entire SQS message unacknowledged. Previously successful records can repeat. A failed acknowledgment can also cause redelivery. The worker never deletes originals or drains the DLQ.
6. JSON log fields identify UTC time, process, message, attempt and stage. `processingTimeMs` measures image conversion. `elapsedMs` also includes S3 download and upload. Neither measures queue wait. Source filenames, message bodies, receipt handles and credentials stay out of application logs.

**Why retries work.** The message is hidden during its 120-second visibility window. If the worker dies, SQS can deliver that same message to a new process after the window. The Phase 4 heartbeat extends visibility and the processing lease for active jobs. Delivery remains at least once.

**Why retry bad images.** Demonstration policy deliberately leaves bad images unacknowledged so SQS can isolate them after three receives. A later production policy could quarantine permanent failures sooner. SQS redrive alone does not update job metadata.

## Repeat the checks

```powershell
& $python -m pytest tests/unit/test_worker.py -v -W error
& $python -m pytest tests/unit -q -W error
```

The [worker tests](../tests/unit/test_worker.py) use real image bytes and mocked AWS clients. They verify decoding, multiple records, source and prefix guards, malformed bodies, test events, bounded reads, failures at all AWS stages, deterministic retries, stop signals and polling backoff. Neither command needs a live AWS account.

For the current live check use [Phase 4 verification](metadata.md), which supports retained DLQ evidence. The older Phase 3 test below requires empty project buckets and queues, including the DLQ. Stop competing producers and consumers. The optional prefix guard rejects unrelated keys after receiving them. Receiving unrelated work can change its visibility and receive count.

```powershell
& $python -u -m tests.integration.sqs_worker_flow --run-live
$LASTEXITCODE
```

The [verification program](../tests/integration/sqs_worker_flow.py) checks the identity, names, queue settings and idle state before its 57 small uploads. Allow several minutes. The expected exit is 0.

| Experiment | Pass condition |
| --- | --- |
| 1 JPEG with spaces, plus sign and accented key | Content returned from S3 matches Phase 1 output and the receipt was acknowledged. |
| 50 sequential JPEG, PNG and WebP uploads | All output files decode, agree byte for byte with the local transform and have matching acknowledgments. |
| 3 uploads while stopped | Visible backlog reaches three and a new worker processes the backlog. |
| 1 forced interruption | A child is terminated after encoding and before S3 PUT. The replacement receives the same message ID on a later attempt and saves the correct result. The real queue timeout remains 120 seconds. |
| 2 corrupt uploads | Text and truncated JPEG each fail three attempts and reach the real DLQ. Only these test receives use a five-second visibility override. |

The verifier inspects and removes its two disposable DLQ messages, then deletes only its run's originals and matching outputs. It never purges queues. The normal worker leaves failed messages in the DLQ for inspection. If interrupted, inspect the printed prefix and match any remaining objects and events before cleanup. Never clear unrelated data.

**Cost and scope.** At the [Mumbai rates](infrastructure.md#costs-and-limits), 112 object writes cost about $0.00056 before credits. The small reads, SQS requests and temporary storage keep the estimated test total below $0.01. This is an estimate, not a billing report or a throughput benchmark. These tests use synthetic images.

## Access and troubleshooting

- Worker permissions include identity verification, `sqs:ReceiveMessage` and `sqs:DeleteMessage` on the jobs queue, `s3:GetObject` on input objects and `s3:PutObject` on output thumbnails. The verifier additionally needs fixture upload, read, list and cleanup access on these project buckets, queue attribute reads, and receive and delete access on the project DLQ.
- **configuration_failed** — check the variable name, profile session and region. Run both PowerShell helpers again. Do not share secret keys.
- **record_failed** — use the stage and error. `INVALID_IMAGE` means the input failed validation. `PreconditionFailed` can mean the original changed. `AccessDenied` requires checking the relevant bucket or queue permission.
- **No progress** — confirm the worker is running, check for competing receivers, then inspect queue counts. Avoid console polling during a live run. An empty receive does not prove a queue has no in-flight messages.
- **No thumbnail after a crash** — wait for the visibility timeout and restart a worker. A local machine does not automatically replace a terminated process.
