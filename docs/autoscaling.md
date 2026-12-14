# Phase 7 · Queue-driven Fargate capacity

[Five-item checklist](../README.md#required-implementation-checklist) · [Terraform](../terraform/autoscaling.tf) · [Alarms](../terraform/cloudwatch.tf) · [Task protection](../worker/protection.py) · [Benchmark runner](../load-testing/benchmark.py)

## The control loop

An upload creates an SQS job. SQS publishes `AWS/SQS` metrics with the queue name as a dimension. The backlog alarm observes **ApproximateNumberOfMessagesVisible** on `pixelflow-dev-jobs`. Application Auto Scaling receives the alarm action, computes a capacity adjustment, and updates the desired task count. ECS starts or stops Fargate tasks to approach that target. A newly started task must pull the image, initialize and poll SQS before it can help.

The queue keeps accepting work while a worker is unavailable. CloudWatch and Application Auto Scaling are needed to adjust capacity. If the alarm or scaling policy is unavailable, existing healthy workers can continue to drain jobs at their current rate. If ECS cannot start tasks, compare desired, pending and running counts, service events, Fargate quota, subnet addresses, image pull and task logs.

| Terraform controls | Capacity bounds | Policy actions |
| --- | --- | --- |
| `run_worker=false` | 0–0 | No workers, scaling policies, dashboard, alarms or metric filters. Container Insights disabled. |
| `true`, `worker_mode=one` | 1–1 | Fixed baseline. Monitoring enabled. |
| `true`, `worker_mode=auto` | 1–5 | Scale out on backlog and in on sustained idle. |
| `true`, `worker_mode=five` | 5–5 | Fixed comparison. Monitoring enabled. |

Terraform sets the initial service count, then ignores changes to `desired_count`. [RegisterScalableTarget](https://docs.aws.amazon.com/autoscaling/application/APIReference/API_RegisterScalableTarget.html) adjusts capacity to the registered bounds when they change. Equal minimum and maximum force a fixed count. This keeps a Terraform refresh from resetting a busy service to one. The dormant target remains registered at 0–0. Confirm actual capacity using ECS. A Terraform output with minimum and maximum alone cannot confirm running tasks.

Terraform owns the digest-pinned task definition until CI is implemented. Publish an immutable image tag first, then select the verified tag via `worker_image_tag`. Revising the task definition registers a new revision before deregistering the prior one. Preserve the selected image when restoring a demo. A later CI rollout must have one clear owner of the service revision to avoid an unintended rollback.

### Alarm thresholds

The scale-out alarm uses a one-minute maximum, one evaluation period (`datapoints_to_alarm = 1`) and threshold 20. The step boundaries below are offsets from 20. [AWS step scaling](https://docs.aws.amazon.com/autoscaling/application/userguide/step-scaling-policy-overview.html) includes each lower bound and excludes its upper bound for scale-out. Scale-out cooldown is 30 seconds; scale-in cooldown remains 60 seconds.

| Visible count | Relative interval | Action |
| --- | --- | --- |
| 0–19 | Below threshold | No scale-out |
| 20–99 | [0, 80) | Add one |
| 100–299 | [80, 280) | Add two |
| 300 and above | [280, infinity) | Add four, capped at five |

The idle alarm sums the maximum waiting and maximum in-flight counts. It requires three evaluated one-minute samples at zero. An incomplete pair is dropped from the expression. Missing data is nonbreaching. Delayed publication can postpone decisions, and evaluation may use prior real samples. Each scale-in subtracts one task down to the active minimum. An empty waiting queue alone is unsafe because a worker may have received a message and still be writing its thumbnail.

[Task scale-in protection](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task-scale-in-protection-endpoint.html) is enabled through the local ECS agent at the first receipt in a burst. The worker refreshes at subsequent receipt boundaries after 60 seconds and releases protection on an empty five-second poll or shutdown. The three-minute expiry bounds stale protection. This avoids a remote protection call for every image. Very long individual jobs could exceed the protection window. If the agent fails, the worker logs the error, rate limits retries, and relies on lease renewal, graceful shutdown, conditional writes and SQS redelivery. A direct StopTask is a separate administrative operation. It is useful for disruption testing even when scale-in protection is active.

**Permissions.** The task role adds only `ecs:GetTaskProtection` and `ecs:UpdateTaskProtection` on tasks in the project cluster. The execution role still pulls ECR and writes logs. The Terraform operator needs Application Auto Scaling target and policy management, permissions for the ECS service-linked role on first registration, CloudWatch alarm actions and the earlier ECS/IAM permissions. The benchmark operator needs S3 fixture access, SQS attributes and DLQ receive, DynamoDB batch query and reconciliation, ECS inspection, Application Auto Scaling describe calls and CloudWatch read access. LT-07 additionally uses StopTask on one verified task. LT-09 sends exactly three messages to the project queue. Keep operator rights outside the worker.

## Controlled reproduction

Use the same private state and verified profile from [opening the existing environment](containers.md#open-the-existing-environment). Use the dev service only, with empty buckets and an empty source queue. Historical DLQ messages can remain. Stop other uploaders, consumers and local reconcilers. Approval for a previous run does not authorize a rerun.

From the `pixelflow` directory, run local checks and prepare a new local dataset. Python 3.12, Pillow, Boto3 and pytest are pinned in the existing requirements. Rendering uses standard Python. Docker is needed for image changes. The generated images take about 731 MB of local storage. The benchmark uses the first N sorted textured JPEGs, rotating landscape, portrait and square. These are synthetic textured inputs.

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m pytest tests/unit -W error
terraform -chdir=terraform fmt -check -recursive
terraform -chdir=terraform validate
terraform -chdir=terraform test
$root = Join-Path $privateDir ("run-" + (Get-Date -Format yyyyMMdd-HHmmss))
$data = Join-Path $root 'textured'
$out = Join-Path $root 'evidence'
& $python load-testing/generate_images.py --count 2000 --width 2048 --height 1536 --seed 42 --complexity textured --formats JPEG --output $data
& $python load-testing/generate_corrupted.py --output "$root/bad"
```

The generator also supports PNG, WebP, multiple formats, dimensions, seed and complexity. Use the specified JPEG inputs for this comparison. The runner refuses to overwrite an existing case directory. A repeated experiment needs a separate results folder.

### Set the mode with an approved plan

Use this block for each mode in order, changing the mode before planning. Always review the actual saved plan. Get explicit approval for each apply and the associated load before proceeding. A saved plan applies immediately when executed.

```powershell
$env:TF_VAR_run_worker = 'true'
$env:TF_VAR_worker_mode = 'one'
$env:TF_VAR_demo_processing_delay = '0'
terraform -chdir=terraform plan -out="$planPath"
terraform -chdir=terraform show "$planPath"
# Execute only after explicit approval of the reviewed plan
terraform -chdir=terraform apply "$planPath"
. .\terraform\worker-env.ps1
aws ecs describe-services --cluster pixelflow-dev --services pixelflow-dev-worker --query 'services[0].[desiredCount,runningCount,pendingCount]'
```

The benchmark checks account, region, resource names, redrive policy, image digest, CPU, memory, task counts, zero delay and scaling configuration. Each group requires its own approved mode. Wait for each run and cleanup to finish before proceeding.

| Mode | Approved command | Expected experiment |
| --- | --- | --- |
| one | `& $python -u load-testing/benchmark.py --dataset $data --out $out --threads 25 --run-live --cases LT-01 LT-02 LT-03 LT-07 --replay` | 100, 500 and 1,000 valid images, plus 500 with a controlled StopTask. LT-09 reconstructs three S3 event records using keys, timestamps and ETags from LT-01. |
| auto | `& $python -u load-testing/benchmark.py --dataset $data --out $out --threads 25 --run-live --cases LT-04 LT-06` | 1,000 and 2,000 valid images. Each test starts at one task, waits for multiple tasks and the automatic return to one. |
| five | `& $python -u load-testing/benchmark.py --dataset $data --out $out --threads 25 --run-live --cases LT-05 LT-08` | 1,000 valid images and then a mixed batch of 1,000 valid and ten corrupt images. Five corrupt fixture types appear twice. |

LT-07 checks protection and stops a task with real backlog. SIGTERM permits graceful completion of the current record. This is a supervised service interruption. The [Phase 4 process termination test](metadata.md) covers abrupt failure with an unfinished claim. LT-08 allows native SQS redrive with three receives and a 120-second visibility timeout. Only matching DLQ events are reconciled. The script never purges the DLQ. Historical messages may become briefly invisible while being inspected.

For a live explanation, open the [CloudWatch dashboard](https://ap-south-1.console.aws.amazon.com/cloudwatch/home?region=ap-south-1#dashboards/dashboard/pixelflow-dev). Compare queue age and depth, in-flight messages, task counts, CPU, memory and throughput. Read the actual policy activity in a second verified session.

```powershell
aws application-autoscaling describe-scaling-activities --service-namespace ecs --resource-id service/pixelflow-dev/pixelflow-dev-worker --scalable-dimension ecs:service:DesiredCount --query 'ScalingActivities[].[StartTime,StatusCode,Description]'
aws cloudwatch describe-alarms --alarm-names pixelflow-dev-backlog pixelflow-dev-idle --query 'MetricAlarms[].[AlarmName,StateValue,StateReason]'
```

CloudWatch can lag direct API observations. In the final **fixed five** window, before shutdown, capture metrics and generate the local report. Retry evidence capture if logs are still arriving. Do not upload again.

```powershell
& $python load-testing/evidence.py --out $out
& $python load-testing/report.py --out $out
Start-Process -FilePath (Join-Path $out 'index.html')
```

If an experiment times out, inspect its run manifest, uploads, samples and interruption report. Identical object keys must never be overwritten. Check DynamoDB and both queues, preserve pending inputs for recovery, and remove only the exact verified test keys. A planned terminal timeout is 1,000 seconds for the smaller batches and 1,800 seconds for batches of at least 1,000. The automatic return-to-one observation has a separate 1,100-second limit. These timeouts do not stop AWS resources. Do not leave a paid service unattended.

**Optional classroom delay.** Set `TF_VAR_demo_processing_delay` to a value between zero and ten seconds, for example 2, in a separately approved demonstration deployment. It adds a pause during the protected claim. Reset it to zero for performance tests. The benchmark refuses delayed tasks. A delayed demonstration requires separate labeling and cannot be used in the comparison.

### Return to idle

With evidence exported, set `$env:TF_VAR_run_worker = 'false'`, `$env:TF_VAR_worker_mode = 'one'` and `$env:TF_VAR_demo_processing_delay = '0'`. Save and inspect a fresh plan. The target should become 0–0, Container Insights disabled and temporary monitoring removed. Automatic mode also needs its two policies removed. Apply only with explicit approval. Wait until ECS shows 0/0/0, then verify both bounds and no policies. A final plan should exit 0.

```powershell
aws application-autoscaling describe-scalable-targets --service-namespace ecs --resource-ids service/pixelflow-dev/pixelflow-dev-worker --query 'ScalableTargets[].[MinCapacity,MaxCapacity]'
aws application-autoscaling describe-scaling-policies --service-namespace ecs --resource-id service/pixelflow-dev/pixelflow-dev-worker --query 'length(ScalingPolicies)'
terraform -chdir=terraform plan -detailed-exitcode
```

## Reading the exports

Each directory has an upload CSV with start, finish and errors, a job CSV and a time series of SQS attributes and ECS counts. Job results use the batch index and exact expected keys. Upload success alone cannot finish a run. The collector waits for all expected DynamoDB statuses to be COMPLETED or FAILED. It verifies thumbnail keys and S3 object existence before scoped deletion. The Phase 5 acceptance test additionally downloaded and decoded thumbnails.

- Total duration runs from the client start marker just before the first sample to the last recorded terminal timestamp. It includes upload time. Clock skew between machines can affect cross-system timing.
- Conversion latency measures the Pillow operation. End-to-end latency runs from the S3 event timestamp to completion or final DLQ reconciliation. Wait time uses S3 event to claim start for single-attempt jobs. Retried rows store the latest claim start so their wait is excluded from that aggregate.
- P50 and P95 use nearest ranks. Peak queue and task values are sampled. The 3–6 second samples during processing and 15-second samples during drain can miss short spikes. SQS counts are approximate. Scaling response is the first observed extra running task after batch start.
- Processing throughput uses successes divided by time from first claim to last terminal state. Overall throughput divides successes by total duration. A mixed batch includes retry and reconciliation time. Replays and post-batch scale-in are outside those durations.
- Speedup divides the one-worker time by the comparison time. Percentage reduction is 100 times one minus comparison time divided by baseline time. The report verifies identical dataset hashes, release, upload concurrency and zero delay.
- LT-10 requires a deployed presigned URL API and belongs with Phase 8. The direct tests cover the S3 event pipeline. The local Docker/ECR release does not satisfy the CI requirement scheduled for Phase 9.

## Cost model

The per-batch figures estimate marginal cost before credits. The [regional AWS price lists](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/index.json) were checked for Mumbai. Each worker costs about $0.01797/hour, combining 0.25 × $0.04256 vCPU-hour, 0.5 × $0.004655 GB-hour and $0.005/hour public IPv4. See [Fargate billing](https://aws.amazon.com/fargate/pricing/) and [VPC pricing](https://aws.amazon.com/vpc/pricing/).

The model integrates the sampled running count through terminal observation. It assumes one [S3](https://aws.amazon.com/s3/pricing/) input PUT, one output PUT per success at $0.005/1,000 and one GET per input at $0.004/10,000. It allows three [SQS](https://aws.amazon.com/sqs/pricing/) requests per input at $0.40/million, 12 [DynamoDB](https://aws.amazon.com/dynamodb/pricing/on-demand/) write units including index changes at $0.71/million and roughly 2 KB of worker logs per job at $0.67/GB. It does not itemize retries, all read operations, polling, task startup, shared monitoring, storage or idle intervals. These estimates cannot replace a posted AWS bill.

See [monitoring costs](observability.md#cost-controls) for custom metrics, Container Insights and dashboards. Temporary monitoring exists only during supervised runs. At idle the new image, metadata, retained short-lived logs and queue contents may still incur usage charges. The $5 monthly budget alerts do not enforce a spending cap.

## Repeated-trial analysis and backlog-per-task comparison

Repeated live trials on `pixelflow-dev:4` ([details](benchmark-results.md#repeated-trial-verification-one-r1r3-and-auto-r1r2-pixelflow-dev4)) confirmed why a 1,000-image burst scales `~1.17x` faster in `auto` mode despite five running tasks reaching `4.89x` steady throughput in `LT-05`:

1. **Scale-out detection (`~157–173 s`)**: Amazon SQS publishes `ApproximateNumberOfMessagesVisible` at 1-minute resolution, and `pixelflow-dev-backlog` evaluates `1` 60-second `Maximum` period before Application Auto Scaling schedules new Fargate tasks (`~19–25 s` startup). By the time all 5 tasks run (`~182–192 s`), the warm single task has already drained `~808–899` of the `1,000` messages.
2. **Gradual scale-in (`~10.6–11.7 min`)**: `pixelflow-dev-idle` requires `3` consecutive 60-second minutes at `waiting + busy == 0`, and `pixelflow-dev-queue-in` removes only `1` task per step with a `60 s` cooldown (`5 -> 4 -> 3 -> 2 -> 1`, 4 steps). This avoids thrashing across closely spaced batches while capping extra idle Fargate time at under 12 minutes (~$0.01/run total across the scaling tail).
3. **Why raw queue depth (`>= 51`) vs backlog-per-task vs high-resolution metrics**:

| Option | Metric & Policy | Effect on 1,000-Image Short Bursts | Effect on Sustained Multi-Thousand Bursts | Monthly Cost Impact | Risk / Trade-off |
| --- | --- | --- | --- | --- | --- |
| **Current (`terraform/autoscaling.tf`)** | SQS `ApproximateNumberOfMessagesVisible` (`period = 60 s`, threshold `>= 51`, steps `+1/+2/+4`) | `157–173 s` detect; `1.13–1.20x` speedup | Reaches `5` tasks within 1 alarm cycle (`~20 img/s` sustained) | **$0.00 extra** (standard AWS/SQS metric) | Threshold ignores already-running tasks; fine up to `max_capacity = 5`, slightly eager at higher caps |
| **Backlog-per-task (Metric Math / Target Tracking)** | `(Visible + NotVisible) / MAX([1, RunningTasks])` on ECS/SQS `60 s` metrics | Still waits for `60 s` SQS metric publication (`~150–180 s` detect) | Prevents over-scaling when `>= 5` tasks already drain a moderate backlog | **$0.00 extra** (if Metric Math `< 10` alarms) | CloudWatch alarm Metric Math requires Container Insights `RunningTaskCount`; AWS Target Tracking imposes rigid `15`-datapoint (`15 min`) scale-in delay and still lags short bursts |
| **High-res worker / API backlog emitter + `worker_concurrency`** | Custom `10 s` PutMetricData metric + concurrency `> 1` per `0.25 vCPU / 512 MiB` task | Could cut scale-out detect from `~165 s` toward `~30–45 s` | Faster ramp-up, modest concurrency gains on small images | **~$0.30/metric-mo** + PutMetricData API fees | Concurrency `> 1` inside `512 MiB` risks Linux `OOMKilled` (`exit 137`) when multiple 16M-pixel RGBA images (`~64–96 MiB` decoded frames + resize buffers) execute simultaneously without raising task memory |

**Recommendation**: Keep the deployed `>= 51` step scaling and `1`-job-per-task (`512 MiB`) worker limit unchanged unless production traffic shifts from intermittent 1k demos to sustained multi-hour pipelines or task memory is upgraded to `1024 MiB`. No Terraform changes have been applied without explicit review.
