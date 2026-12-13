# Worker release and evaluation guide

## Audit and design

On 13 December the first audit found an empty public repository, no workflows or release script, a local Python 3.12 worker, Lambda handler, React dashboard and three Terraform roots. The API lives in the main root. The existing integration drivers send real events, so CI runs the processor, mocked services, API journeys, browser tests and offline benchmark checks instead. The primary AWS resources already exist.

A read-only check in Mumbai found the service on revision 2 with zero desired and running tasks, a 10 MiB environment limit and no container probe. ECR already had immutable phase-prefixed tags and scan-on-push. ECS already used rolling updates, minimum healthy 100%, maximum 200% and a circuit breaker with rollback. The execution role pulls images and writes logs. The task role operates the queue, objects, metadata and task protection. Neither role needs a deployment permission. No GitHub OIDC provider or protected deployment environment was present.

The design keeps infrastructure changes separate from worker releases. The only proposed AWS additions for federation are the provider, one role and its inline policy, disabled by default. No pipeline creates infrastructure, changes capacity, publishes the site or sends test uploads.

```mermaid
flowchart LR
  P[PR or push to main / manual] --> C[Read-only CI]
  A[Manual main SHA] --> G[Activation and ref gate]
  G --> C
  C --> T[Python and API]
  C --> F[React and browser]
  C --> I[Mock Terraform roots]
  C --> D[Docker and Trivy]
  T & F & I & D --> R[Required result]
  R -->|Approved release run only| E[Protected worker-production]
  E --> S[Rebuild and rescan]
  S --> O[Short-lived OIDC session]
  O --> H[ECR SHA tag and digest]
  H --> U[ECS rolling update]
  U --> V{Revision, count, health and digest}
  V -->|Pass| Y[Release evidence]
  V -->|Fail| B[Restore previous revision and fail run]
```

## Show the checks

1. Open [CI runs](https://github.com/SyedAsad108/PixelFlow/actions/workflows/ci.yml) and select a commit. Compare the SHA with the source and open each job summary. The `required` job fails on any skipped, cancelled or failed prerequisite. A pull request checks GitHub's merge result. A main push checks the actual commit.
2. [CI](../.github/workflows/ci.yml) has read-only repository access. There is no deployment token, AWS secret, backend state, ECR login or live integration command. Dependencies come from the hashed Python locks, npm lock, pinned provider and commit-pinned Actions. Update both Python locks together with `uv pip compile --python 3.12 --universal --no-header --generate-hashes -o requirements-dev.lock requirements-dev.txt` and the equivalent command for `worker/requirements.txt` and `worker/requirements.lock`. Rebuild, scan and review before merging.
3. [Image verification](../scripts/check_image.py) checks Linux x86-64, UID and GID 10001, entrypoint, stop signal and commit label. A read-only, disconnected container with dropped capabilities checks the 10 MiB override and healthy, stalled and recovered probe states. Trivy checks OS and Python packages from the saved image without a Docker socket. Any High or Critical finding, including unfixed vulnerabilities, scanner failure or missing scan class blocks release. Other counts appear in the summary. Refresh the pinned base and scanner regularly.
4. Demonstrate failure handling safely with `python -m pytest -v tests/unit/test_release.py`. Show the unhealthy-task case, the automatic rollback case and the competing-revision case. These use mocks. They cannot prove a live AWS release or earn that evidence by themselves.

## Required controls before a future live demo

**Release is off.** Provisioning IAM, activating the environment, starting workers and running a release require separate authorization. Do not use a release run to debug IAM against a live service.

- Protect main with review of workflow, deployment script, container and IAM changes. Require the CI result. Configure GitHub environment `worker-production` with selected branch **main only**, no tags, required reviewers and no bypass. Prevent self-review with a second reviewer. Without a suitable reviewer or equivalent effective protection, leave deployment disabled. These settings are outside this repository.
- The [trust policy](../terraform/github.tf) matches the actual immutable owner and repository ID prefix plus the exact environment, and the STS audience. GitHub's environment subject replaces its branch subject. Branch restrictions at the environment are essential. Recheck with `gh api repos/SyedAsad108/PixelFlow/actions/oidc/customization/sub` before activation. See [GitHub's AWS OIDC guide](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws).
- Review a plan using the existing protected state and `enable_worker_release=true`. If an account-wide GitHub provider now exists, reconcile its ownership before planning creation. Review every unrelated infrastructure difference. Keep this variable enabled in private inputs while federation is in use. Applying any plan needs explicit approval.
- The release role can push to the worker repository and check its settings, register only worker-family revisions, tag on creation, pass only the two ECS roles to ECS tasks and update the designated service with this family. ECR login and describing definitions use regional wildcard resources. Listing Fargate tasks is cluster-conditioned. Task reads are restricted to this cluster. Review [ECS authorization details](https://docs.aws.amazon.com/service-authorization/latest/reference/list_ecs.html). A trusted releaser can run code with the task role, so protect the workflow and reviewers accordingly.
- Store only the target account number in environment secret `WORKER_ACCOUNT_ID`. No AWS keys. Set repository variable `WORKER_RELEASE_ENABLED=true` only after the controls above are verified. Restore it to false after the demo. Obtain separate approval to bring the service to a stable nonzero fixed size and later return it to zero. Never run Terraform or another release concurrently.
- Terraform bootstraps an image by tag and owns infrastructure. After creation, the service ignores desired count and task definition changes because scaling and CD own them. The Terraform digest output identifies the bootstrap image only. Inspect the actual service for the active revision. A future CPU, role, limit or other task template change needs a separately reviewed revision rollout. Changing Terraform alone will not roll the service. Retained revisions and immutable images need an explicit inventory and approved cleanup. Keep both rollback targets and their images.

## Supervised release and rollback

After authorization, select [Release worker](../.github/workflows/deploy.yml) on main and supply its full 40-character SHA. The workflow reruns CI, serializes releases, waits for the environment, scans the exact release build and checks that main still points to the reviewed commit. Only the final job can request an OIDC token. The AWS action checks the account. The script checks the identity, service, current ACTIVE definition, role names and previously running digest before any push.

The tag is the full commit. The image configuration hash ties the scanned bytes and revision label to the single-platform ECR manifest. An existing SHA tag is reusable only for that same hash. A rebuild with different bytes fails closed and needs a newly reviewed commit. ECS receives the manifest digest, never a moving tag. The [release script](../scripts/release_worker.py) copies registration fields and user tags, strips response-only metadata and changes only the worker image when a probe exists. For the legacy definition it also appends `ENABLE_LIVENESS=true` and the local socket health check. It refuses a missing, duplicated or changed 10 MiB limit. Network settings and capacity stay on the service.

For one desired worker, 100/200 allows one replacement alongside the old worker. Queue consumers need no HTTP traffic switch, load balancer or second target group. Rolling deployment uses existing ECS controls and can temporarily double worker capacity. Blue-green traffic routing would add little for a shared SQS queue. The [ECS circuit breaker](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/deployment-circuit-breaker.html) can restore the most recent completed deployment on start or health failures. It does not prove the intended image won.

The verifier requires one completed PRIMARY deployment, the exact revision, nonzero desired equal to running, zero pending, all task and worker states RUNNING, the expected digest and HEALTHY probe results. The old revision without a probe is explicitly identified as running only. A mismatch, failed rollout or ten-minute timeout fails the run. The script verifies ECS's automatic recovery or requests the saved ACTIVE revision and verifies it again. A third revision stops recovery to avoid overwriting another operator. A confirmed recovery still leaves the release red.

**Interrupted run or failed recovery.** Capture the failed run URL, previous revision number and digest. Inspect current service events, deployment state and task health. If a different operator has taken over, coordinate first. With separate recovery approval and verified AWS identity, use the exact recorded revision instead of subtracting one. The following example assumes the verified Mumbai session. Never run it during the local demo.

```powershell
$cluster = 'pixelflow-dev'
$service = 'pixelflow-dev-worker'
$old = Read-Host 'Previous verified task definition ARN'
aws ecs describe-task-definition --task-definition $old --query 'taskDefinition.[status,family,revision,containerDefinitions[0].image]'
# Only after confirming ACTIVE, family, digest, account, capacity and approval
aws ecs update-service --cluster $cluster --service $service --task-definition $old --query service.taskDefinition
aws ecs wait services-stable --cluster $cluster --services $service
aws ecs describe-services --cluster $cluster --services $service --query 'services[0].[taskDefinition,desiredCount,runningCount,pendingCount,deployments[].rolloutState]'
$ids = (aws ecs list-tasks --cluster $cluster --service-name $service --query taskArns --output json | ConvertFrom-Json)
aws ecs describe-tasks --cluster $cluster --tasks $ids --query 'tasks[].[taskDefinitionArn,lastStatus,healthStatus,containers[].imageDigest]'
```

Check all returned tasks against the previous known-good revision and manifest and verify counts as above. A cancelled runner cannot guarantee client-side recovery. Save sanitized summaries, commit SHA, before and after revisions, actual task health and an approved end-to-end thumbnail check for the evaluator. A running process alone does not establish a successful conversion.
