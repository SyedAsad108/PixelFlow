# Phase 8C · Hosting and backend preparation

**13 December 2026 · CloudFront blocked by AWS account verification.** The private site bucket is populated. No public URL exists. The [local dashboard](frontend.md) remains available.

## Hosting incident

The approved [website root](../infra/site/main.tf) runs independently of the ECS stack. Its reviewed plan contained 44 creations and zero updates or removals. Before the single apply the caller, saved plan SHA-256 and 36 asset hashes matched. Terraform recorded 42 resources. S3 in Mumbai contains 36 website objects, an ownership control, encryption and public access blocking. CloudFront origin access control and the response headers policy exist. The distribution and its distribution-specific bucket read policy remain absent.

[Read-only verification](evidence/phase-8c-site.txt) matched every deployed object to the local build and confirmed an anonymous request for index.html returned 403. ECS desired, pending and running counts remained zero. No user image buckets were published. Never bypass this problem by enabling public S3 access.

### AWS Support case draft

**Subject** — Verify account for CloudFront distribution creation

Please verify my account for Amazon CloudFront. I am hosting a small educational React application using a private S3 origin in ap-south-1 and CloudFront origin access control. CreateDistributionWithTags returned HTTP 403 with request ID `redacted`. The AWS message was “Your account must be verified before you can add new CloudFront resources.” Please let me know which account verification steps are needed.

Use [AWS Support](https://console.aws.amazon.com/support/home#/) while signed in to the approved account. No support case was submitted by the assistant.

### Recovery and cost

The private local backend is under `%LOCALAPPDATA%\PixelFlow\dev\site`. Preserve the Terraform data directory and state. The old 44-resource plan was partially applied and cannot be reused. A refreshed review plan has two additions, no updates or deletions. After AWS verifies the account, check for drift, match the artifact hashes and obtain explicit approval for exactly one new apply. Verify HTTPS, response headers, anonymous S3 denial, browser routes and JPEG download. A static distribution serves the local demo and archived benchmarks. Its CSP restricts connections to the same origin. Future live integration requires separately reviewed origins, authentication and a new build.

The 2,299,434 bytes of private site data cost approximately $0.00006 per month at a rounded $0.025 per GB-month plus requests. This is an estimate before allowances and taxes. No distribution is serving billable traffic. See [S3 pricing](https://aws.amazon.com/s3/pricing/) and [CloudFront pay-as-you-go pricing](https://aws.amazon.com/cloudfront/pricing/pay-as-you-go/). A future 1 GB of traffic and 10,000 HTTPS requests from India would be about $0.12 at the listed paid rates after allowances. The $5 budget is an alert only. Removing this origin requires separate approval of a site-only destroy plan.

## Local changes and verification

- **25 MiB** means 26,214,400 bytes, inclusive. The worker default, .env.example, OpenAPI, signing validation, React checks, and proposed ECS environment agree. The separate decoded limit remains 16 million pixels. The currently registered ECS task still specifies 10 MiB. Starting it without a reviewed change would retain that old limit.
- [API infrastructure](../terraform/api.tf) is disabled until site_origin is the exact deployed HTTPS CloudFront origin. It includes Cognito with administrator-only enrollment, a public code grant client, JWT authorization on ten routes, a metrics group check, per-bucket CORS, throttling, a scoped Lambda role, three-day default logs and a write-only SecureString value from an ephemeral variable. Use a protected, cryptographically random cursor key of at least 32 bytes. Never put it in tracked files. Preserve site_origin between plans after activation. Unsetting it would propose removing API resources.
- [Owner index and TTL](../terraform/dynamodb.tf) are conditional on the API. [Queue policies](../terraform/sqs.tf) deny insecure client calls. [Reliability controls](../terraform/reliability.tf) support a reviewed same-account SNS topic, a separately permissioned non-deleting demo DLQ observer and opt-in worker liveness. The observer temporarily hides up to ten messages per visit and cannot be activated on dev. It only reconciles existing owned rows. A confirmed notification subscriber and independent alarm tests are still required.
- The [local worker probe](../worker/health.py) uses a Linux abstract socket and a 180-second progress threshold. A read-only, non-root Docker run without networking verified healthy, stalled and recovered states. An existing image without this code must keep the probe disabled. A new digest, live health test and negative deployment test need separate approvals.
- [State bootstrap](../infra/state/main.tf) is an independent candidate root. It proposes encrypted, versioned and locked S3 state under distinct dev, demo and site keys. Nothing was provisioned or migrated. Restrict each operator to its own key and lock before use. Review bootstrap, backup, migration, recovery and final removal separately. Keep local state outside the repo.

### Reproduce the checks

Use the [Python setup](backend.md) and a current Terraform CLI (minimum 1.11). Package the backend before the enabled configuration tests. The ZIP uses the installed Python 3.12 SDK packages and an explicit worker subset. The packaging script imports the extracted handler without system packages. It does not upload the bundle.

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python scripts/package_api.py
& $python -m pytest tests/api tests/unit -q -W error
& $python scripts/audit_evidence.py
terraform -chdir=terraform fmt -check -recursive
terraform -chdir=terraform test
terraform -chdir=infra/site test
terraform -chdir=infra/state test
```

Build the frontend first as described in the [dashboard guide](frontend.md). Initialize each Terraform root for local mock testing with its own data directory and `init -backend=false -lockfile=readonly` in a fresh copy. Do not run against an empty state for the existing deployment.

[Python and package results](evidence/phase-8c-local.txt) · [Main Terraform results](evidence/phase-8c-terraform.txt) · [Additional checks](evidence/phase-8c-review.txt)

The idle service preview, with API disabled, proposes two additions, two updates and one removal. It would replace the task-definition revision, update the ECS service and source queue policy, and create the DLQ policy. No such apply was authorized or performed. No live identity provider, managed observer, remote state, end-to-end browser path, LT-10 or CI release is claimed.
