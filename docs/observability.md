# Phase 6 · CloudWatch monitoring

> **Phase 7 update** · The steps below describe the fixed one-worker run. Use `worker_mode=one` for a repeat. The backlog threshold is now 51. Automatic mode connects the backlog and idle alarms to scaling policies. The [scaling runbook](autoscaling.md) explains who controls capacity and how to shut down.

[Demo evidence](evidence/phase-6-charts/index.html) · [Measured data](evidence/phase-6-cloudwatch.json) · [Test run](evidence/phase-6-live.txt) · [Infrastructure](../terraform/cloudwatch.tf) · [Dashboard](../terraform/dashboard.tf)

## What to show in the viva

Start with the waiting queue, then follow one message through the worker. While a receipt is hidden, SQS counts it as in flight. A successful worker commits metadata in DynamoDB, emits `thumbnail_written` and acknowledges the receipt. A failed attempt emits `record_failed` and leaves the message for retry. The worker writes structured JSON to stdout. ECS sends it to `/ecs/pixelflow-dev-worker` through the awslogs driver. Log streams identify tasks, while `workerId` identifies a Python process. Use `batchId`, `imageId` and `messageId` to follow a job across retries.

CloudWatch combines **metrics** for time-series observations, **logs** for event details, **alarms** for threshold evaluation and a **dashboard** for the operator. Missing monitoring data makes diagnosis harder. Existing work can still flow through S3, SQS, ECS and DynamoDB unless a dependency such as task log initialization fails. A missing sample does not establish that a queue is empty or a task is stopped. Confirm actual task counts with ECS.

| Chart | How to interpret it |
| --- | --- |
| Waiting and in flight | One-minute maxima of visible and hidden messages. A zero waiting count alone can hide active work. |
| Queue age | Approximate seconds for the oldest eligible message. Retries can reorder the queue. |
| Dead-letter queue | Visible messages awaiting review. A historical message already existed. SQS automatic redrive is best observed using the DLQ visible count. |
| SQS activity | Sums of sent, received and deleted operations. A retry can produce another receive without another upload. |
| Fargate utilization | Service CPU and memory averages, scoped by cluster and service. Short bursts may be averaged down. |
| Task counts | Desired is the service target. Running is the observed task count. [Classic Container Insights](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/Container-Insights-metrics-ECS.html) supplies both while enabled. |
| Completions | Sum of successful log events per calendar minute. A partial minute is unsuitable for projecting sustained capacity. |
| Conversion latency | Mean and P95 of `processingTimeMs` for successful images. P95 estimates the time at or below which 95% of conversions finish. Use the batch query for batch P95. Averaging minute percentiles gives a misleading result. |
| Failed attempts | Every `record_failed` event counts once. Use the DynamoDB status after DLQ reconciliation for the final number of failed images. |

The [three metric filters](../terraform/cloudwatch.tf) create `PixelFlow/dev` series without image, batch or worker dimensions. Unique IDs belong in logs because each dimension combination adds a separately billed time series. The application does not need permission to publish metrics. A log filter starts counting new events after creation. Use Logs Insights for earlier events within retention.

### Alarms

The informational backlog alarm checks for at least 50 waiting messages. The age alarm checks for at least 120 seconds. DLQ checks for one visible message. Processing errors checks for two failed attempts in a minute. Idle requires three successive one-minute maxima of zero for both visible and in-flight jobs. Its expression treats missing samples as busy. Missing data alone does not trigger an alarm. All five have **no actions**. A CloudWatch alarm state can lag a short spike. Check the time series and state history independently. The AWS Budget emails operate separately. Scaling policies are outside Phase 6.

### Queries and permissions

In Mumbai, open **CloudWatch → Logs Insights → Saved queries → pixelflow-dev**. Set the UTC window to the batch time and select the worker log group. `failures` lists failed attempts. Copy an image ID into `image` in place of `REPLACE_IMAGE_ID`. Use `retries` for the last attempt, `workers` for count and latency per worker, `activity` for worker comparison by minute, `throughput` for batch completions per minute and `latency` for mean and P95 by batch. The [verification command](../tests/integration/cloudwatch_dashboard.py) reads the actual saved definitions and adds a batch filter. After logs expire, use the local JSON and exported charts.

For example, run this in Logs Insights on the worker group during retention.

```text
filter batchId = "phase6-c5fd5ccadd05423e90e960da8d6fd48f" and event = "thumbnail_written"
| stats count(*) as processed, avg(processingTimeMs) as avgMs, pct(processingTimeMs, 95) as p95Ms by workerId
```

The Terraform operator needs CloudWatch dashboard and alarm management, Logs group retention, metric filters, saved queries, tagging and ECS cluster/service updates. A reviewer needs CloudWatch GetDashboard, GetMetricData, GetMetricWidgetImage, DescribeAlarms and DescribeAlarmHistory plus Logs DescribeQueryDefinitions, StartQuery and GetQueryResults. The live test also requires the existing dev permissions for ECS inspection, S3 fixture uploads and removal, SQS attributes, read-only DLQ receipt inspection and DynamoDB reconciliation. DLQ receives briefly hide messages and increment receive counters. They do not delete them. The ECS task and execution roles are unchanged.

## Cost controls

[CloudWatch pricing](https://aws.amazon.com/cloudwatch/pricing/) and [billing rules](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/cloudwatch_billing.html) explain hourly proration. Estimates below use the [Mumbai AWS price list](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonCloudWatch/current/ap-south-1/index.json) and [AWS dashboard rate](https://docs.aws.amazon.com/solutions/latest/automated-security-response-on-aws/cost.html). USD figures exclude credits, taxes and shared Free Tier allowances.

| Component | While enabled, before allowances | After approved idle apply |
| --- | --- | --- |
| One dashboard, nine charts | $3 per full month for the dashboard | Removed, $0/month |
| Five alarms | Four single metrics plus two inputs to the idle expression at $0.10 each, about $0.60 per full month | Removed, $0/month |
| Three custom series | $0.30 per metric-month, up to $0.90 if all three publish every hour | Filters removed, no new samples, $0/month |
| Classic Container Insights | AWS's Fargate example uses up to 38 series for one cluster, service and task family, about $0.016 per active hour at $0.30 per metric-month before exemptions, plus logs | Explicitly disabled, $0/month for new metrics |
| Saved queries and two log groups | No recurring charge for the definitions. Logs can incur ingestion, storage and scan costs. | Both groups retain logs for three days by default. Existing data can incur storage until expiry. |

AWS lists allowances for three dashboards with up to 50 metrics each, ten qualifying alarm metrics and ten qualifying custom metrics. Eligibility and consumption are account-wide. Do not assume a zero bill. Queries, chart image exports and metric retrieval can also incur usage charges. The worker and public IPv4 cost about $0.018/hour combined while running. The short supervised test was estimated below $0.05. Check Billing for actual usage after posting. ECR, DynamoDB, S3, SQS and any other account activity are separate. The $5 budget sends alerts at $4 and $5. It does not stop spending.

## Repeat a supervised demonstration

Use PowerShell 7 in the repository. Open the [existing environment](containers.md#open-the-existing-environment) in both terminals. Use the same private local Terraform state, default profile, expected account and Mumbai region. Do not use an empty backend. Stop any competing consumers. Keep the DLQ reconciler off while testing. Review the preflight checks in [monitoring_alarms.py](../tests/integration/monitoring_alarms.py). Use a new evidence directory for a repeat run.

```powershell
terraform -chdir=terraform fmt -check -recursive
terraform -chdir=terraform validate
terraform -chdir=terraform test
& $python -m pytest tests/unit -W error
$env:TF_VAR_run_worker = 'true'
terraform -chdir=terraform plan -out="$planPath"
terraform -chdir=terraform show "$planPath"
```

Starting from the verified idle Phase 6 stack, expect nine additions and two updates. Review every resource. Obtain explicit approval for this saved plan, the 102 uploads and the later shutdown. For the measured backlog, in terminal two run the following **only after approval** while ECS is idle.

```powershell
$demo = Join-Path $privateDir ("demo-" + (Get-Date -Format yyyyMMdd-HHmmss))
New-Item -ItemType Directory -Path $demo
& $python -u -m tests.integration.monitoring_alarms --run-live | Tee-Object "$demo/run.txt"
```

After the backlog is visible, allow about one minute for sampling, then apply the approved plan in terminal one with `terraform -chdir=terraform apply "$planPath"`. The test waits up to 12 minutes for startup. Open [the live dashboard](https://ap-south-1.console.aws.amazon.com/cloudwatch/home?region=ap-south-1#dashboards/dashboard/pixelflow-dev). Watch the queue drain, inspect the two retrying jobs and wait roughly six minutes for native SQS redrive. Expect 100 acknowledgments, two FAILED items after three attempts each, and deletion of only this batch's 102 originals and 100 thumbnails. If interrupted, preserve inputs for retries and inspect the printed prefix before any manual cleanup.

Allow CloudWatch time to publish the increased DLQ count. In terminal two, use the reported run details. A missing data point can be retried without another upload.

```powershell
$run = Get-Content "$demo/run.txt" | Select-Object -Index 1 | ConvertFrom-Json
$start = ([datetimeoffset]$run.start).ToUniversalTime().ToString('o')
& $python -m tests.integration.cloudwatch_dashboard --start $start --batch $run.batch --baseline $run.dlqBaseline --output "$demo/results.json" --charts "$demo/charts"
```

Expect 15 populated chart series, seven successful queries, six failed attempts and a passing verification. This uses an isolated window of at most one hour. Save the evidence before removing the dashboard. If the verification fails, examine timestamps and service health promptly and use the approved shutdown plan to avoid ongoing charges.

In terminal one, review the separate shutdown plan.

```powershell
$env:TF_VAR_run_worker = 'false'
terraform -chdir=terraform plan -out="$planPath"
terraform -chdir=terraform show "$planPath"
```

Only the service count and cluster setting should change. The dashboard, five alarms and three filters should be the only removals. With explicit approval for that exact plan, run `terraform -chdir=terraform apply "$planPath"`. This is a scoped update. Never run a full destroy for a demo shutdown.

```powershell
aws ecs describe-services --cluster pixelflow-dev --services pixelflow-dev-worker --query 'services[0].[desiredCount,runningCount,pendingCount]'
aws ecs describe-clusters --clusters pixelflow-dev --include SETTINGS --query 'clusters[0].settings'
aws cloudwatch list-dashboards --dashboard-name-prefix pixelflow-dev
aws cloudwatch describe-alarms --alarm-name-prefix pixelflow-dev
aws logs describe-metric-filters --log-group-name /ecs/pixelflow-dev-worker
aws logs describe-query-definitions --query-definition-name-prefix pixelflow-dev --query 'length(queryDefinitions)'
terraform -chdir=terraform plan -detailed-exitcode
```

Expect zero desired, running and pending tasks, disabled Container Insights, no demo dashboard, alarms or filters, seven saved queries and exit code 0 for a clean plan. The worker log group and performance group use `log_retention_days`, default 3. Existing metric history can remain visible after shutdown.
