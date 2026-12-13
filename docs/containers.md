# Phase 5 · The worker on ECS Fargate

> **Current deployment** · Phase 7 uses release `phase7-b156740a5ba7`. Follow the [scaling runbook](autoscaling.md) for capacity settings, approvals and shutdown. This page records the earlier fixed-capacity exercise. Choose `worker_mode=one` for that exercise.

The same Python process runs inside Docker on a laptop or in a Linux Fargate task. S3 and SQS are the entry points. No application port, inbound security group rule, load balancer or NAT gateway is needed. The service has two explicit settings. `run_worker=true` requests one task for the demonstration. `false` requests none and is the default. There are no scaling policies yet.

**Verified on 13 December 2026.** [The live test](evidence/phase-5-live.txt) checked 102 cloud outputs. ECS automatically replaced the first task while desired count stayed one. The [CloudWatch sample](evidence/phase-5-cloudwatch.json) shows the distinct workers and the [final inventory](evidence/phase-5-final.txt) verifies both clean exits. The service is now idle. Terraform's [final plan](evidence/phase-5-drift.txt) found no changes.

## Architecture and ownership

| Component | Configuration and failure behavior |
| --- | --- |
| [Docker](../worker/Dockerfile) | Python 3.12 on Alpine, Linux AMD64, non-root UID/GID 10001, exec-form entrypoint, no writable root required. Only Python modules and runtime requirements enter the image. |
| [ECR](../terraform/ecr.tf) | Private `pixelflow-dev-worker`, AES256, immutable tags, scan on push. The ECS task uses the resolved manifest digest. A missing release fails the lookup before launching a new worker. |
| [Network](../terraform/network.tf) | Dedicated VPC, two public subnets in separate Mumbai zones, Internet Gateway and TCP 443 egress only. Tasks receive a public IP for outbound calls. No inbound rules. Public HTTPS egress is broader than AWS-only access. A production deployment could use private subnets and VPC endpoints. |
| [IAM](../terraform/iam.tf) | The execution role lets ECS pull one repository's images and send logs to one group. The task role lets Python read originals, write and verify thumbnails, consume the source queue and update the job table. It cannot purge the DLQ or delete originals. |
| [ECS](../terraform/ecs.tf) | Cluster `pixelflow-dev`, service `pixelflow-dev-worker`, 256 CPU units (0.25 vCPU), 512 MiB, `awsvpc`, no ports, dropped Linux capabilities and a 90-second stop timeout. The scheduler replaces a stopped task when desired capacity is one. A deployment circuit breaker enables rollback when a previous successful deployment exists. |
| CloudWatch Logs | Group `/ecs/pixelflow-dev-worker`, stream `ecs/worker/<task-id>`, three-day retention. Inspect `task_role_verified`, `worker_started`, `thumbnail_written`, `acknowledged` and `worker_stopped`. Dashboards and alarms belong to Phase 6. |

The [AWS task role](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task-iam-roles.html) supplies short-lived application credentials. The [execution role](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task_execution_IAM_role.html) is used by ECS infrastructure. The worker checks the STS assumed-role identity against `EXPECTED_TASK_ROLE`, requires the ECS credential endpoint variable and rejects static credential variables in ECS mode. Logs contain the verified role name, never tokens. On SIGTERM the worker finishes the active receipt. A new receipt returned during shutdown is immediately released. If shutdown outlasts the stop timeout, SQS visibility and [claim expiry](metadata.md) allow recovery.

## Open the existing environment

Use PowerShell 7 from the repository root, the same private state directory and the existing AWS profile. Check the account independently. Do not apply from a new empty state for this stack.

```powershell
$python = '.\.venv\Scripts\python.exe'
$expected = Read-Host 'Intended 12-digit AWS account ID'
. .\terraform\session.ps1 -ProfileName default -ExpectedAccount $expected
. .\terraform\worker-env.ps1
$env:TF_VAR_budget_email = Read-Host 'Existing budget alert email'
terraform -chdir=terraform output worker_service
```

Do not start a local consumer during the ECS demonstration. The local reconciler remains a separate operator tool. Keep it stopped during isolated tests. Preserve the Phase 4 DLQ evidence.

## Build and verify Docker

Use Docker Desktop in Linux container mode. Run these commands with no active cloud consumer and empty test buckets.

```powershell
docker version
docker build --platform linux/amd64 --provenance=false --progress=plain -t pixelflow-worker:phase5 worker
docker run --rm --network none --read-only pixelflow-worker:phase5 --help
& $python -m pip install -r requirements-dev.txt
& $python -m pytest tests/unit -q -W error
& $python -u -m tests.integration.docker_worker_local --run-live
```

The [local verifier](../tests/integration/docker_worker_local.py) uses STS GetFederationToken with a 15-minute session narrowed to the project queue, one input key, one output key and one DynamoDB item. It passes that temporary session over stdin to the child process without copying a profile into Docker. The caller must support GetFederationToken. The test compares the real JPEG, verifies the acknowledgment and sends Docker stop. It removes its S3 fixtures. See [the build](evidence/phase-5-build.txt) and [container result](evidence/phase-5-local.txt).

## Bootstrap and release

For this deployment, ECR was created and populated before the ECS plan. A **fresh** environment needs a bootstrap step. Use the existing infrastructure configuration for the environment and start with the session helper and budget settings above. Skip the worker output helper until the environment exists. For a new stack, create a repository-only plan with `terraform -chdir=terraform plan -target=aws_ecr_repository.worker -out="$planPath"`. Review it and obtain explicit approval before `terraform -chdir=terraform apply "$planPath"`. Use a full plan for subsequent deployment. Avoid targeting for normal updates.

The current release already exists. Do not overwrite an immutable tag. To publish a new build after approval, use the image ID as a version suffix and push to the private repository.

```powershell
$repo = terraform -chdir=terraform output -raw worker_repository
$registry = $repo.Split('/')[0]
$id = docker image inspect pixelflow-worker:phase5 --format '{{.Id}}'
$tag = 'phase5-' + $id.Split(':')[1].Substring(0,12)
$release = "$repo`:$tag"
aws ecr get-login-password --region $env:AWS_REGION | docker login --username AWS --password-stdin $registry
docker tag pixelflow-worker:phase5 $release
docker push $release
docker logout $registry
aws ecr describe-images --repository-name pixelflow-dev-worker --image-ids imageTag=$tag --query 'imageDetails[0].imageDigest'
aws ecr describe-image-scan-findings --repository-name pixelflow-dev-worker --image-id imageTag=$tag --query '[imageScanStatus.status,imageScanFindings.findingSeverityCounts]'
```

The reviewed release is `phase5-94e36517389b`. The [ECR digest](evidence/phase-5-push.txt) agrees with the local build. The [initial Debian-based image](evidence/phase-5-initial-scan.txt) reported 19 high-severity findings and was excluded from deployment. The [updated Alpine image scan](evidence/phase-5-scan.txt) completed with no reported findings. A registry scan is limited to its coverage at scan time. The older image remains private in ECR. Do not deploy the old tag. Terraform currently owns the task revision, image reference and desired capacity. Before adding CI deployment or autoscaling, transfer ownership of the corresponding fields deliberately.

## Supervised demonstration

```powershell
terraform -chdir=terraform fmt -check -recursive
terraform -chdir=terraform validate
terraform -chdir=terraform test
$env:TF_VAR_run_worker = 'true'
# For a different published release set TF_VAR_worker_image_tag to its verified tag.
terraform -chdir=terraform plan -out="$planPath"
terraform -chdir=terraform show "$planPath"
```

Require **explicit approval** before executing `terraform -chdir=terraform apply "$planPath"`. A saved plan applies without another prompt. Check that the digest and account are correct. Since [Phase 6](observability.md), enabling one worker also enables Container Insights and restores the dashboard, five alarms and three metric filters.

```powershell
aws ecs describe-services --cluster pixelflow-dev --services pixelflow-dev-worker --query 'services[0].[desiredCount,runningCount,pendingCount]'
aws logs tail /ecs/pixelflow-dev-worker --since 10m
```

Expect one desired, one running and zero pending. The [live acceptance test](../tests/integration/ecs_service_e2e.py) is an explicit, supervised action. It uploads 102 small images, stops one specific test task with StopTask, waits for ECS to replace it and cleans up that run's S3 files. It needs approval before running. It does not change service capacity.

```powershell
& $python -u -m tests.integration.ecs_service_e2e --run-live
$LASTEXITCODE
```

The verifier requires CloudWatch evidence tying both workers to their tasks, the expected digest, distinct role identities, correct DynamoDB records, decodable JPEGs and receipt acknowledgments. It checks the initial image, a sequential batch of 100 and a final upload on the replacement. This is a functional test, not an autoscaling benchmark.

To end a demonstration, export monitoring evidence first, set `$env:TF_VAR_run_worker = 'false'`, save a fresh plan and inspect it. Expect the service count to drop to zero, Container Insights to be disabled and the nine temporary monitoring resources to be removed. Obtain explicit apply approval, then run the saved plan. Verify desired, running and pending counts all return to zero. Confirm the old tasks reached STOPPED. Full cleanup requires separate approval and must account for private ECR images, log groups, queries, the ECS service, networking and IAM resources in addition to the [original stack](infrastructure.md).

## Costs and troubleshooting

At Mumbai list prices checked 13 December 2026, [Fargate](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonECS/current/ap-south-1/index.json) costs $0.04256 per vCPU-hour and $0.004655 per GB-hour. The [public IPv4 address](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonVPC/current/ap-south-1/index.json) adds $0.005 per hour. One 0.25 vCPU, 0.5 GB task therefore costs about **$0.01797/hour, $0.43/day or $13.12 for 730 hours** before credits and other usage. Replacement or rolling updates can briefly overlap tasks. The $5 budget is an alert, not a spending cap.

[ECR storage](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonECR/current/ap-south-1/index.json) is $0.10/GB-month. [CloudWatch](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonCloudWatch/current/ap-south-1/index.json) lists $0.67/GB of standard log ingestion and $0.03/GB-month of log storage. Registry storage, S3, DynamoDB, SQS and logs can still incur charges with no tasks running. These are estimates. Check Billing for actual charges.

- **No task starts** — check service events, public routing, execution role, image digest, quotas and availability. A task with no public IP in these public subnets cannot use the Internet Gateway for outbound pulls.
- **Worker exits at startup** — inspect the log stream for configuration or role failures. Verify `EXPECTED_TASK_ROLE`, the regional SQS URL and deployed table name. Never add static AWS keys to the task.
- **Unexpected worker ID** — stop other consumers before starting the supervised check. A replacement preserves service capacity, while the queue and lease protect unacknowledged jobs.
