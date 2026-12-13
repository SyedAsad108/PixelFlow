# Phase 2 · S3 to SQS in Mumbai

**Goal** — accept uploads now and process them later. S3 keeps the original bytes. Amazon SQS buffers small notifications containing the bucket and object key. There is no running worker in this phase. Uploading a file cannot produce a thumbnail yet.

[Deployment evidence](evidence/phase-2-apply.txt) · [Budget check](evidence/phase-2-budget.txt) · [Live checks](evidence/phase-2-live.txt) · [Drift check](evidence/phase-2-drift.txt)

## Resources and dependencies

| Terraform file | Resource in dev | Reason and failure behavior |
| --- | --- | --- |
| [providers.tf](../terraform/providers.tf) | Mumbai, `ap-south-1` | The provider rejects a different account. S3 and SQS use the same region. The bucket suffix derives from account, region and environment. |
| [s3.tf](../terraform/s3.tf) | `pixelflow-dev-originals-redacted` | Receives originals. An unsuccessful upload cannot produce an object-created job. |
| [s3.tf](../terraform/s3.tf) | `pixelflow-dev-thumbnails-redacted` | Holds future results with no notifications. This prevents an output from starting another job. |
| [sqs.tf](../terraform/sqs.tf) | `pixelflow-dev-jobs` | Standard queue with 20-second long polling, 120-second visibility, four-day retention and three receives. With consumers offline, messages wait until received or expired. |
| [sqs.tf](../terraform/sqs.tf) | `pixelflow-dev-dlq` | Isolates exhausted messages. Only the jobs queue is allowed as a redrive source. Retention is 14 days measured from the original Standard queue enqueue time. |
| [budget.tf](../terraform/budget.tf) | `pixelflow-dev-monthly` | Account-wide USD 5 monthly cost budget. Actual spend above 80% and 100% triggers email. An unavailable or delayed notification leaves the data path running. |

Both buckets have all four public access blocks, ACLs disabled, SSE-S3 encryption, an explicit denial of insecure transport and `force_destroy = false`. Both queues use SQS-managed encryption. The AWS provider applies `Project=PixelFlow`, `Environment=dev` and `ManagedBy=Terraform` on taggable resources. The sixteen managed entries include separate security configurations and policies.

The DLQ is created before the jobs queue. The queue policy grants S3 permission to send using the exact input ARN and owning account. This grant does not override separate same-account IAM permissions. Terraform installs the policy before the notification because S3 validates its destination with a test event. The route covers all object creation operations without a filename filter. If queue access breaks, examine the resource policy and reconcile stored originals against delivered work. A successful PUT alone proves only storage.

**Viva example** — a consumer receives one message, and that message becomes temporarily invisible. If the consumer crashes before deletion, the message becomes eligible for delivery again. After repeated receives without deletion, SQS moves it to the DLQ. Leaving a message untouched in a queue does not count as a retry. Standard delivery permits duplicates and reordering. The live log shows batch key 3 arriving before key 0. Future workers must handle duplicates.

## Costs and limits

Mumbai list rates checked against the [S3 regional price file](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonS3/current/ap-south-1/index.json) and [SQS regional price file](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSQueueService/current/ap-south-1/index.json) published 10 December 2026. These are estimates in USD before credits, taxes and other account usage.

| Meter | Rate | Example |
| --- | ---: | ---: |
| S3 Standard storage, first tier | $0.025 per GB-month | 1 GB retained for a month costs $0.025 |
| S3 PUT, COPY, POST or LIST | $0.005 per 1,000 | 14 PUTs cost $0.000070 |
| S3 GET and other Tier 2 requests | $0.004 per 10,000 | 100 requests cost $0.000040 |
| SQS Standard, paid tier | $0.40 per million | 200 request units cost $0.000080 |
| AWS Budgets monitoring with email | No monitoring fee | No budget actions configured |

The short fixture check should cost under $0.01 at these rates. This is an estimate, not a measured bill. No EC2, ECS, public IPv4, NAT gateway, load balancer or customer-managed KMS key is provisioned. S3 storage and request charges can accumulate with new use. Do not assume credits or Free Tier allowances remain. [AWS Budgets alerts can lag usage](https://docs.aws.amazon.com/cost-management/latest/userguide/budgets-managing-costs.html) and cannot cap spending. See [budget pricing](https://aws.amazon.com/aws-cost-management/aws-budgets/pricing/).

## Open the existing environment

Use PowerShell 7, AWS CLI v2 and Terraform 1.9 or later in the 1.x series. This checkout was tested with 1.15.5 and the locked HashiCorp AWS provider 6.75.0. Keep [the provider lock file](../terraform/.terraform.lock.hcl) with the code.

**Always initialize via the session script for this deployment.** The local backend uses `%LOCALAPPDATA%\PixelFlow\dev\terraform.tfstate` outside OneDrive. The provider cache, backend metadata and saved review plan are also under that directory. Protect these files and keep an encrypted backup. The state and plan may contain the email and account details even when CLI output is redacted. A checkout on a different machine does not have the state. Never apply against empty state for this existing environment. Use a secure remote backend with locking before sharing administration.

Start at the repository root. Verify the account ID independently in the AWS console. The prepared CLI profile is `default`. Prefer temporary credentials or an approved IAM Identity Center profile when configuring another machine. Never pass access keys into Terraform variables or source files.

```powershell
Set-Location terraform
$expected = Read-Host 'Enter the intended 12-digit AWS account ID'
. .\session.ps1 -ProfileName default -ExpectedAccount $expected
terraform state list
terraform output
```

Phase 2 had 16 managed entries. The [Phase 4 table](metadata.md) added one. [Phase 5](containers.md) adds a repository and 16 container, role, network and logging resources. The script sets the profile, account guard, region, environment and backend path, then runs `terraform init`. Do not publish unredacted queue URLs or state.

## Validate and review

```powershell
terraform fmt -check -recursive
terraform validate
terraform test
$env:TF_VAR_budget_email = Read-Host 'Budget alert email'
$env:TF_VAR_monthly_budget_usd = '5'
terraform plan -detailed-exitcode
$LASTEXITCODE
```

Formatting should exit successfully without listing files. Expect successful validation and [ten mock tests](evidence/phase-5-terraform-tests.txt). Mock tests use synthetic provider responses. Plan exit 0 means no changes, 1 means an error and 2 means review the proposed differences. Use the same approved email as before to avoid subscriber changes. The default Phase 5 service count is zero. Review `run_worker` before applying a plan.

For a new deployment or approved change, review an exact saved plan. Never reuse the already applied review file. [terraform.tfvars.example](../terraform/terraform.tfvars.example) shows optional nonsecret overrides. No overrides are needed for the current stack.

```powershell
terraform plan -out="$planPath"
terraform show "$planPath"
```

Only after **explicit approval** of that plan, the deployment command is `terraform apply "$planPath"`. Terraform does not ask for confirmation when supplied a saved plan. Recheck state and run the drift command afterwards.

## Verify event delivery

The [opt-in script](../tests/integration/phase2.py) runs against the deployed stack. Use it only on isolated, idle Phase 2 queues with no worker or competing tests. Receiving even an unrelated message changes its visibility and receive count. The script stops on unrecognized records and never purges queues. Keep the same configured shell in `terraform/`.

```powershell
$python = '..\.venv\Scripts\python.exe'
& $python -m pip install -r ../tests/integration/requirements.txt
& $python ../tests/integration/phase2.py --run-live
$LASTEXITCODE
terraform plan -detailed-exitcode
$LASTEXITCODE
```

Allow several minutes. Boto3 makes signed AWS API calls and Pillow creates tiny JPEGs. Both commands should exit 0 after a successful deployment.

1. Verify caller identity, region, public access blocks, private policies, input route, output isolation, queue encryption and redrive target.
2. Handle the input bucket's special `s3:TestEvent` separately. Upload one JPEG with a space and literal plus sign. Decode S3's URL-encoded key and check the source bucket.
3. Upload ten JPEGs and match ten unique keys regardless of ordering. Delete only recognized messages with their current receipt handles.
4. Upload one output JPEG and poll for 20 seconds. The absence of an output notification rule is the primary check. A quiet poll alone is limited evidence.
5. Receive a dedicated input event without deleting it. Check initial invisibility and the return of the same message ID after the configured 120 seconds. Delete with the new receipt handle.
6. Receive a different event three times, shortening only that message's visibility to two seconds each time. Confirm real SQS redrive, inspect the matching DLQ event and remove that disposable message. Queue defaults stay unchanged.
7. Check for residual events and remove the 14 objects under this run's unique prefix. On interruption, inspect only the printed prefix and its matching events before retrying. Do not clear other workloads.

From the repository root, `& .\.venv\Scripts\python.exe -m pytest tests/unit -q` includes [nine offline tests](../tests/unit/test_phase2.py) for record decoding, isolation, redrive, visibility and cleanup. They use mocks and do not launch the live script.

## Permissions and troubleshooting

- **Deployment identity** needs STS identity verification, S3 bucket and configuration management, SQS queue and attribute management, resource tagging and AWS Budgets permissions for the budget, notifications and subscribers. Scope resource permissions to this environment where supported. Block Public Access stays enabled.
- **Test identity** needs bucket configuration reads, object PUT and DELETE on the two test prefixes, queue attribute reads and SQS receive, change visibility and delete message operations. It has no need for queue purge. No worker IAM role is created in Phase 2.
- **Destination validation failed** — compare both regions, the source ARN, account condition and destination queue policy. Check for IAM or organization-level denies before retrying a plan.
- **No delivery** — check the uploaded bucket, route and competing receivers. Avoid opening the SQS console poller during tests. CloudWatch counters and queue counts may lag.
- **Access denied on Budgets** — check account billing access with the administrator. Verify the monthly budget and both recipients in Billing and Cost Management. Do not deliberately incur charges to trigger alerts.

## Cleanup after evaluation

Keep the private state and export redacted evidence first, including DynamoDB rows and DLQ evidence. Verify account, region and `terraform state list`. Check both buckets for retained data and empty only approved, disposable project objects. Inspect `terraform plan -destroy`. Running `terraform destroy` requires separate explicit approval. Verify empty state and confirm the project buckets, queues, DynamoDB table and monthly budget no longer exist in AWS. Preserve the evidence. No destroy operation is part of Phase 2 verification.

Further reading includes [S3 destination permissions](https://docs.aws.amazon.com/AmazonS3/latest/userguide/grant-destinations-permissions-to-s3.html), [visibility timeout](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-visibility-timeout.html), [Standard DLQ retention](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-dead-letter-queues.html) and [Terraform mock tests](https://developer.hashicorp.com/terraform/language/tests/mocking).
