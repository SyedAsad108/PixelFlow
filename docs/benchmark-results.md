# Phase 7 measurements · Mumbai, 13 December 2026

[Offline comparison charts](evidence/phase-7/index.html) · [Summary CSV](evidence/phase-7/summary.csv) · [Full statistics](evidence/phase-7/summary.json) · [Reproduction guide](autoscaling.md)

## What changed when the queue grew?

For one burst of 1,000 uploads, five workers ready at the start finished in **47.93 seconds**. Starting with one worker and letting AWS add capacity took **194.41 seconds**. Keeping just one worker took **234.16 seconds**. The timing of capacity matters for a short burst.

| Experiment | Workers | Batch time | Speedup | Time saved | Overall images/s | P95 conversion | P95 end to end |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [LT-03](evidence/phase-7/LT-03/result.json) | One | 234.16 s | 1.00× | — | 4.27 | 123 ms | 207.56 s |
| [LT-04](evidence/phase-7/LT-04/result.json) | Automatic 1–5 | 194.41 s | 1.20× | 16.98% | 5.14 | 124 ms | 176.43 s |
| [LT-05](evidence/phase-7/LT-05/result.json) | Five | 47.93 s | 4.89× | 79.53% | 20.87 | 134 ms | 28.43 s |

**Why the gap?** In LT-04 the desired count rose to five after 163.75 seconds. All five were running at the 182.47-second observation. Four new workers completed 152 images together. By comparison, LT-05 began with all five ready. Each processed between 196 and 202 images. The biggest difference is time spent waiting for a worker. P95 image conversion remained close across modes.

The comparison used identical generated JPEG bytes, checked by SHA-256, a single container digest, 25 upload threads, 0.25 vCPU and 512 MiB per worker, a 300-pixel thumbnail bound and zero artificial delay. Each mode was measured once. The workload is synthetic. Results include transfer and scheduling variability. The fixed-five timer excludes provisioning those tasks. Autoscaling includes scale-out time during the run. Neither timer includes the later shutdown. This comparison cannot establish long-term cost savings or production throughput.

## Scaling evidence

The [deployed policies](evidence/phase-7/policies.json) linked queue alarms to Application Auto Scaling. The backlog alarm used the main queue's `ApproximateNumberOfMessagesVisible`. Both experiments used the same thresholds and a minimum of one. The service returned to that minimum before the next run started. The [active Terraform check](evidence/phase-7-active-drift.txt) reported no changes while desired capacity was five.

| Experiment | Sampled peak waiting | First five running | Last job | Back to one | AWS history |
| --- | ---: | ---: | ---: | ---: | --- |
| LT-04 · 1,000 images | 927 | 182.47 s | 194.41 s | 884.42 s | [Policy actions](evidence/phase-7/LT-04/scaling.json) · [Samples](evidence/phase-7/LT-04/samples.csv) |
| LT-06 · 2,000 images | 1,800 | 244.05 s | 290.75 s | 948.19 s | [Policy actions](evidence/phase-7/LT-06/scaling.json) · [Samples](evidence/phase-7/LT-06/samples.csv) |

All times above are relative to each run's start. The [one-minute CloudWatch samples](evidence/phase-7/cloudwatch.json) and direct SQS attribute samples are approximate and taken at different times. Their peaks can differ. The two automatic runs each recorded **1 → 5 → 4 → 3 → 2 → 1**. Scale-in was intentionally gradual. Even with a 60-second cooldown, the observed successful decrements were roughly two minutes apart. Idle alarm evaluation, metric delivery and scheduling all contribute to that time.

LT-06 completed 2,000 images with no failures. The original worker processed 1,281 and the additional four processed 719. Across stable sample intervals before the last job, throughput was about 4.42 images/s with one running task and 19.77 images/s with five. This is a within-run observation. Only one queue burst was measured at this size.

**Tuning decision.** Both batches crossed the highest step at the first scale-out, so lowering the backlog threshold would not have added more capacity at that observation. Keep the 51/201/501 steps for this demonstration. A predictable short burst benefits from workers already running. A longer or irregular burst can use automatic capacity. Investigate publication and evaluation latency before reducing cooldowns. Repeated trials would be needed to choose production settings.

## Reliability and workload checks

| Test | Evidence and outcome |
| --- | --- |
| [LT-01](evidence/phase-7/LT-01/result.json) | One worker completed 100 uploads in 25.91 seconds. |
| [LT-02](evidence/phase-7/LT-02/result.json) | One worker completed 500 uploads in 116.95 seconds. Sampled backlog peaked at 459. |
| [LT-07](evidence/phase-7/LT-07/result.json) | The supervised StopTask occurred with active protection, 421 waiting messages and one in flight. Running count briefly reached zero. The old worker handled 85 images and its replacement handled 415. All 500 completed in 155.90 seconds. No job needed a second claim. This demonstrates replacement during a workload. See [Phase 4](metadata.md) for abrupt termination with an unfinished claim. |
| [LT-08](evidence/phase-7/LT-08/result.json) | 1,000 valid images completed. Ten corrupt fixtures exhausted three attempts each. Their 30 failure events include 20 retries. The mixed batch took 370.61 seconds including redrive and reconciliation. |
| [LT-09](evidence/phase-7/LT-01/duplicate-events.json) | Replayed three reconstructed S3 notifications from the first batch. All three were recognized as completed duplicates. The original rows kept their completion times and attempt counts. [Replay check](evidence/phase-7-recovery.txt) |
| LT-10 | The presigned API does not exist yet. The corresponding end-to-end benchmark belongs with Phase 8. |

### Collection issues and recovery

CloudWatch Logs returned an empty initial page and a continuation token during LT-09. The original collector timed out. The corrected collector follows all pages. A separate readback confirmed the original three message IDs and unchanged metadata before deleting the test objects. A subsequent LT-03 preflight saw stale nonzero SQS counts and stopped before any upload. The updated preflight waits up to 150 seconds for an idle queue. The live data includes a single upload pass per experiment.

### Cost and final state

The [runbook](autoscaling.md#cost-model) explains the cost model. The exported batch estimates total about $0.17 before credits and omit time outside active runs. Across [all 14 tasks](evidence/phase-7/tasks.json), combined start-to-stop time was 2.82 task-hours, roughly $0.051 of compute and IPv4 including idle time. Part of this is already included in the batch estimates. Do not add the two values together. The $0.25–$0.60 pre-run estimate also allowed for monitoring, reads and other requests. Actual AWS charges were not measured.

The [idle inventory](evidence/phase-7-final.txt) shows zero workers, zero policies, no temporary monitoring and empty input/output buckets. The exported records are historical. Their S3 keys refer to test fixtures removed after validation. All 14 workers emitted a shutdown event. The five tasks processing deliberately corrupt files returned 1 because their cumulative failure count was nonzero. Their logs account for all 30 failed attempts.
