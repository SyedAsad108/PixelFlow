# Worker release and evaluation guide

**Phase 9B** · [Live demonstration steps](live-deployment-demo.md). This revision separates approvals and proposes a 25 MiB worker limit. Do not dispatch the older combined release from earlier commits. The AWS service remains on revision 2 with a 10 MiB limit.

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
  E --> S[Publish builds and scans / other stages verify digest]
  S --> O[Short-lived OIDC session]
  O --> H[ECR SHA tag and digest]
  H -->|Separate registration and deployment approvals| U[ECS rolling update]
  U --> V{Revision, count, health and digest}
  V -->|Pass| Y[Release evidence]
  V -->|Fail| B[Restore previous revision and fail run]
```

## Show the checks

1. Open [CI runs](https://github.com/SyedAsad108/PixelFlow/actions/workflows/ci.yml) and select a commit. Compare the SHA with the source and open each job summary. The `required` job fails on any skipped, cancelled or failed prerequisite. A pull request checks GitHub's merge result. A main push checks the actual commit.
2. [CI](../.github/workflows/ci.yml) has read-only repository access. There is no deployment token, AWS secret, backend state, ECR login or live integration command. Dependencies come from the hashed Python locks, npm lock, pinned provider and commit-pinned Actions. Update both Python locks together with `uv pip compile --python 3.12 --universal --no-header --generate-hashes -o requirements-dev.lock requirements-dev.txt` and the equivalent command for `worker/requirements.txt` and `worker/requirements.lock`. Rebuild, scan and review before merging.
3. [Image verification](../scripts/check_image.py) checks Linux x86-64, UID and GID 10001, entrypoint, stop signal and commit label. A read-only, disconnected container with dropped capabilities checks the 25 MiB and 16-million-pixel settings and healthy, stalled and recovered probe states. Trivy checks OS and Python packages from the saved image without a Docker socket. Any High or Critical finding, including unfixed vulnerabilities, scanner failure or missing scan class blocks release. Other counts appear in the summary. Refresh the pinned base and scanner regularly.
4. Demonstrate failure handling safely with `python -m pytest -v tests/unit/test_release.py`. Show the unhealthy-task case, the automatic rollback case and the competing-revision case. These use mocks. They cannot prove a live AWS release or earn that evidence by themselves.

## Required controls before a future live demo

**Release is off.** Provisioning IAM, activating the environment, starting workers and running a release require separate authorization. Do not use a release run to debug IAM against a live service.

- Protect main with review of workflow, deployment script, container and IAM changes. Require the CI result. Configure GitHub environment `worker-production` with selected branch **main only**, no tags, required reviewers and no bypass. Prevent self-review with a second reviewer. Without a suitable reviewer or equivalent effective protection, leave deployment disabled. These settings are outside this repository.
- The [trust policy](../terraform/github.tf) matches the actual immutable owner and repository ID prefix plus the exact environment, and the STS audience. IAM additionally requires the main ref, repository and owner IDs and environment name. GitHub's environment subject replaces its branch subject. Branch restrictions at the environment are essential. Recheck with `gh api repos/SyedAsad108/PixelFlow/actions/oidc/customization/sub` before activation. See [GitHub's AWS OIDC guide](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws).
- Review a plan using the existing protected state and `enable_worker_release=true`. If an account-wide GitHub provider now exists, reconcile its ownership before planning creation. Review every unrelated infrastructure difference. Keep this variable enabled in private inputs while federation is in use. Applying any plan needs explicit approval.
- The release role can push to the worker repository and check its settings, register only worker-family revisions, tag on creation, pass only the two ECS roles to ECS tasks and update the designated service with this family. ECR login and describing definitions use regional wildcard resources. Listing Fargate tasks is cluster-conditioned. Task reads are restricted to this cluster. The release can read the worker's own log streams for startup verification. A per-operation session policy further separates publish, register and rollout capabilities. Review [ECS authorization details](https://docs.aws.amazon.com/service-authorization/latest/reference/list_ecs.html). A trusted releaser can run code with the task role, so protect the workflow and reviewers accordingly.
- Store only the target account number in environment secret `WORKER_ACCOUNT_ID`. No AWS keys. Set repository variable `WORKER_RELEASE_ENABLED=true` only after the controls above are verified. Restore it to false after the demo. Obtain separate approval to bring the service to a stable nonzero fixed size and later return it to zero. Never run Terraform or another release concurrently.
- Terraform bootstraps an image by tag and owns infrastructure. After creation, the service ignores desired count and task definition changes because scaling and CD own them. The Terraform digest output identifies the bootstrap image only. Inspect the actual service for the active revision. A future CPU, role, limit or other task template change needs a separately reviewed revision rollout. Changing Terraform alone will not roll the service. Retained revisions and immutable images need an explicit inventory and approved cleanup. Keep both rollback targets and their images.

## Supervised release and rollback

After authorization, use the [step-by-step runbook](live-deployment-demo.md) and select one action per dispatch on main. The protected job requires the current full SHA. Only publish rebuilds, scans and pushes. Register binds the approved ECR manifest and configuration digest to that SHA, copies every writable task field and updates the image and byte ceiling. Deploy checks the registered fields again and switches the service to the approved revision. The rehearsal action injects a verifier failure only after a proven 25 MiB baseline exists. The role is disabled by default. No push or pull request invokes these actions.

The existing 100/200 rolling strategy permits temporary overlap for a one-worker service. A shared queue needs no traffic switching or load balancer. The [ECS circuit breaker](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/deployment-circuit-breaker.html) can restore the most recent completed deployment. The verifier checks the specific revision and digest, rollout state, desired and running counts, no pending tasks, the configured health check if present, the startup limits in each 25 MiB task's own stream and a second observation after 30 seconds. Revision 2 has no ECS probe. The migration preserves this absence. Verify a thumbnail independently.

A failed update or verifier triggers a check for ECS recovery and restoration of the captured revision where necessary. A competing third revision stops automated recovery. Recovery must be verified, and the release stays failed. Cancellation can interrupt this process. Use the [supervised recovery steps](live-deployment-demo.md). Rollback to revision 2 restores the old 10 MiB setting.
