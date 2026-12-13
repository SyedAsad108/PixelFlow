# PixelFlow progress

## Phase 9B · GitHub safeguards

[Pull request #1](https://github.com/SyedAsad108/PixelFlow/pull/1) triggered [PR validation](https://github.com/SyedAsad108/PixelFlow/actions/runs/49096209311) for `65cf4d5`. This supplies the missing pull request trigger evidence alongside the earlier main push. Check the [latest main run](https://github.com/SyedAsad108/PixelFlow/actions/workflows/ci.yml?query=branch%3Amain) for the merged revision.

Main requires a pull request, an up-to-date passing `required` check from GitHub Actions and resolved conversations. Protections include administrators. Force pushes and branch deletion are blocked. The solo repository requires zero PR approvals until a second reviewer joins.

Worker releases remain blocked. The release workflow is manually disabled and `WORKER_RELEASE_ENABLED` is false. The worker-production environment allows only the main branch, prevents self-approval and disallows administrator bypass. Its sole listed reviewer is the owner. An independent reviewer and separate authorization are required before enabling releases.

## 13 December 2026 · Phase 9B · Local audit complete, live release blocked

[Demonstration runbook](docs/live-deployment-demo.md) · [CI/CD assessment](docs/rubric-scorecard.md) · [Release controls](docs/releases.md)

- The local audit started from `5b75abe`. Phase 9B targets 26,214,400 bytes and 16,000,000 decoded pixels. AWS still has revision 2 at 10 MiB and zero workers. The private comparison found only two intended changes, the manifest and encoded byte limit. No AWS or GitHub settings changed during the audit.
- GitHub reported unprotected main and no release environment. AWS has no GitHub provider or release role. Trust now proposes immutable IDs, exact audience, environment and main ref. Sessions separate publish, register, deploy and controlled rollback testing. A startup log check reads the effective limits. The existing absence of an ECS container probe is preserved.
- Local evidence includes 190 Python tests, 13 browser tests, 28 mock Terraform checks and a 512 MiB Linux container processing exact-size input at 16 million pixels. The first scan reported five Medium and one Low. An intermediate build failed the High severity gate. The final multi-stage runtime passed with zero reported vulnerabilities. Private evidence and individual approval requests are under ignored artifacts/phase-9b-audit.md.
- Still needed before live acceptance are an independent reviewer, separate AWS approvals, live signed-length enforcement, actual Fargate proof, verified rollback and shutdown. No live scenario or load test was run.

## 13 December 2026 · Phase 9 publication and CI/CD

[Public repository](https://github.com/SyedAsad108/PixelFlow) · [main CI status](https://github.com/SyedAsad108/PixelFlow/actions/workflows/ci.yml) · [Release runbook](docs/releases.md)

- Published the audited workspace to [main](https://github.com/SyedAsad108/PixelFlow/tree/main) in logical commits. The initial push ended at `9fab9af`. Public evidence uses a redacted manifest. Original evidence is retained privately.
- Local checks passed for 167 Python tests including 15 release checks, 11 Playwright tests, 25 main/API, two site and one state Terraform tests. Actionlint, Ruff, mypy, ESLint, API packaging, frontend build and archive verification passed. The local worker scan found zero Critical, zero High, five Medium and one Low finding.
- GitHub release activation stays off. Read-only inspection confirmed zero running workers, revision 2, no container probe and a 10 MiB cap. The Terraform bootstrap now matches 10 MiB. The earlier 25 MiB proposal remains local. A future release adds a probe if absent and verifies the actual running digest. No AWS apply, deployment, capacity change or CloudFront retry in this phase.
- The [first hosted check](https://github.com/SyedAsad108/PixelFlow/actions/runs/49092443258) passed Python, frontend and image checks. Terraform correctly blocked the run because the lockfiles lacked the Linux package hash. Added HashiCorp's signed linux_amd64 selection for AWS 6.75.0 to all three roots, preserving Windows support and read-only initialization. [Current main results](https://github.com/SyedAsad108/PixelFlow/actions/workflows/ci.yml?query=branch%3Amain).
- Live OIDC deployment and verified rollback remain outstanding. CloudFront account verification is still pending.

## 13 December 2026 · Phase 8C

[Deployment report, support case and recovery](docs/phase-8c.md) · [Private origin verification](docs/evidence/phase-8c-site.txt) · [Test summary](docs/evidence/phase-8c-review.txt)

- Increased the per-file cap to 25 MiB locally and in proposed Terraform. The 16-million-pixel guard is unchanged. Actual deployed worker revision still uses 10 MiB.
- The single approved website apply created 42 of 44 resources. CloudFront returned a 403 account-verification requirement. No public distribution exists. A fresh plan shows two additions remaining. No second apply, service update, migration or large load was performed.
- Added optional API, identity, CORS, index, health, alert and isolated DLQ controls, plus a separate state bootstrap proposal. The first isolated Lambda import exposed a dependency on Pillow. Moved the shared exception into a decoder-independent module and verified the rebuilt package. Terraform mocks now explicitly supply their ephemeral test input.
- 152 Python tests, 11 Chrome tests and 25 mocked Terraform runs passed across the three roots. Live cloud authentication, S3 browser checks, monitoring notifications and LT-10 remain open. AWS Support verification and a new individually approved apply are needed before public site verification.

## 13 December 2026 · Phase 8B — React dashboard

[Runbook](docs/frontend.md) · [Frontend](frontend/) · [Test evidence](docs/evidence/phase-8b-local.txt) · [Desktop](docs/evidence/phase-8b-overview.png) · [Mobile](docs/evidence/phase-8b-mobile.png) · [Thumbnail](docs/evidence/phase-8b-details.png)

- Built six responsive views with React, TypeScript, Vite and Tailwind. Added a separate [signed HTTP adapter](frontend/src/http.ts), [browser-only adapter](frontend/src/demo.ts) and [browser tests](frontend/tests/). The local app uses IndexedDB, browser image decoding and JPEG generation. Its chart series and operational readings are illustrative. The benchmark comparison reads the preserved Phase 7 archive.
- Verified 11 Chrome tests including a 375-pixel layout, upload and reload, valid JPEG, PNG and WebP, oversized headers, corrupt data, search, status and batch filters, thumbnail download, keyboard interaction, stale metrics, access denial and intercepted URL expiry. Automated axe checks passed for the six tested pages after darkening sidebar section labels. This does not establish universal accessibility.
- The first OpenAPI generator run required a compatible TypeScript 5.9.3 pin. Test setup initially conflicted with a running Vite instance and three assertions targeted the wrong DOM elements. Corrected the setup and selectors. The temporary clean-install log needed Windows-safe handling of Unicode output.
- Repeated the browser suite from a temporary clean install on port 5187. Regenerated contract types matched, TypeScript and the production build succeeded, and all 11 tests passed again. npm reported zero known dependency vulnerabilities. [Gitleaks](docs/evidence/phase-8b-secrets.txt) found no matches among candidate files. Git history remains unavailable.
- No live AWS service was contacted, no Terraform operation ran and no Git publication occurred. The HTTP adapter uses simulated test endpoints only. Hosted authentication, CORS, live upload and monitoring, unattended DLQ handling and LT-10 remain open.
- **Next** · Phase 8C local infrastructure design, security controls and reviewable plans. No apply, migration, deployment or load is authorized here.

## 13 December 2026 · Phase 8A — Local API

[API guide and commands](docs/backend.md) · [OpenAPI 3.1](backend/openapi.yaml) · [Tests](tests/api/) · [Fresh environment](docs/evidence/phase-8a-local.txt) · [Candidate secret scan](docs/evidence/phase-8a-secrets.txt)

- Added the [Lambda adapter](backend/api.py), [validation and cursors](backend/contracts.py), [DynamoDB transactions and queries](backend/jobs.py), [S3 signing](backend/signing.py) and [operator metrics](backend/monitoring.py). Updated development dependencies for schema checks. No worker, benchmark or infrastructure edits.
- The first replay test exposed mixed Decimal and float timestamp arithmetic. Converted the persisted expiry before calculating signature life. Added a replay regression check. A clean temporary snapshot then passed all 48 API tests and 101 earlier tests with warnings treated as failures. Ruff, package compatibility and the 157-file archive check passed.
- A real local worker processed a simulated delivery, produced a decoded 300 × 200 JPEG from 600 × 400, preserved owner and filename and handled replay in one logical attempt. A second test simulated three corrupt deliveries and repeated DLQ observation. Local fixtures checked ownership, quota rollback, admission, cursor tampering, receipt recovery and missing telemetry.
- These checks use synthetic authorizer events, Moto storage and stubbed telemetry. There was no deployment, AWS resource access, migration, Git publication or new cloud load during Phase 8A. No live JWT, CORS, S3 enforcement, managed DLQ observer or LT-10 claim. Closed upload windows remain distinguishable from terminal failures. Daily signing defaults to 100 grants per owner and admission defaults off.
- **Next** · Phase 8B local React implementation using the reviewed contract. Keep the Git baseline decision and all live actions separate.

## 13 December 2026 · Evaluation audit

[Supplied rubric](docs/evaluation-brief.md) · [Scorecard](docs/rubric-scorecard.md) · [All nine criteria](docs/rubric-audit.md) · [Remediation order](docs/remediation-plan.md) · [Design decisions](docs/architecture-review.md) · [Security findings](docs/security-review.md) · [33 practice questions](docs/viva-practice.md)

- **Baseline** · 30 of 70 internal evidence checks supported on entry. No official grade assigned. The nested Git repository has no commits, tracked files or remote. No real CI release, browser test, rollback or remote-state migration has been demonstrated.
- **Read-only AWS review** · [Inventory](docs/evidence/audit-20261213-aws.txt) and [no-change plan](docs/evidence/audit-20261213-drift.txt) confirmed idle capacity. The source queue and both buckets were empty. Thirteen DLQ messages and three ECR images were retained. No apply, migration, deployment, new load or deletion ran during this review.
- **Local reproduction** · [Isolated snapshot](docs/evidence/audit-20261213-clean-local.txt) passed 101 Python tests and 17 mocked Terraform runs. The [archive check](scripts/audit_evidence.py) validated 157 historical files, 7,110 job identities, 7,100 completions, ten terminal failures, three replays and both automatic scaling histories. These are historical runs.
- **Quality** · [Three lint errors](docs/evidence/audit-20261213-local.txt) corrected in the chart helper and worker tests. [Rerun](docs/evidence/audit-20261213-final.txt) passed, including byte-identical HTML, CSV and JSON regeneration outside the archive. Added Git attributes to protect original line endings and ignore rules for local artifacts.
- **Security** · [Checkov](docs/evidence/audit-20261213-iac-final.txt) reported 69 passed, 20 failed and no skipped checks after two tool setup/CLI failures. All findings are grouped in the threat model. [Direct worker dependencies](docs/evidence/audit-20261213-dependencies.txt) and [Git candidates](docs/evidence/audit-20261213-final-secrets.txt) had no reported matches within scan scope.
- **Next** · Review the source baseline and Phase 8A local API contract. Each future cloud operation requires its own scoped decision. The test-copy check cannot establish Git or AWS recreation. Individual viva readiness remains unassessed.

## Phase 7 — Automatic scaling and load testing

[Offline report](docs/evidence/phase-7/index.html) · [Measured results](docs/benchmark-results.md) · [Reproduction and costs](docs/autoscaling.md) · [Required checklist](README.md#required-implementation-checklist)

| Evidence | Verified result |
| --- | --- |
| [Local tests](docs/evidence/phase-7-local-tests.txt) · [Mock Terraform runs](docs/evidence/phase-7-terraform-tests.txt) | 101 Python tests and 17 Terraform tests passed. The original mock checked a task count now owned by scaling. It now checks the capacity bounds. |
| [Build](docs/evidence/phase-7-build.txt) · [Push](docs/evidence/phase-7-push.txt) · [ECR scan](docs/evidence/phase-7-scan.txt) | The Linux AMD64 image ran as UID 10001 with read-only root and produced a 300-pixel thumbnail. ECR returned the matching digest for `phase7-b156740a5ba7` and no reported findings. The first scan poll was too early. The final scan status was COMPLETE. |
| [Fixed one plan](docs/evidence/phase-7-one-plan.txt) · [Apply](docs/evidence/phase-7-one-apply.txt) | Approved registration of a capacity target, task definition revision, scoped task protection and monitored single-worker mode. LT-01, LT-02 and LT-03 completed 100, 500 and 1,000 uploads. LT-07 recovered after a protected worker was stopped. LT-09 confirmed three duplicate events. |
| [Automatic plan](docs/evidence/phase-7-auto-plan.txt) · [Apply](docs/evidence/phase-7-auto-apply.txt) · [Verified policies](docs/evidence/phase-7/policies.json) · [Live output](docs/evidence/phase-7-auto-live.txt) | AWS scaled 1 → 5 → 4 → 3 → 2 → 1 twice. The 1,000-image automatic run took 194.409 seconds and the 2,000-image run took 290.754 seconds. Terraform reported [no drift during scale-out](docs/evidence/phase-7-active-drift.txt). |
| [Fixed five plan](docs/evidence/phase-7-five-plan.txt) · [Apply](docs/evidence/phase-7-five-apply.txt) · [Live output](docs/evidence/phase-7-five-live.txt) | Scaling actions and both policies removed. LT-05 took 47.927 seconds for the identical 1,000 images. LT-08 completed 1,000 valid uploads and isolated all ten corrupt fixtures. |
| [Worker reconciliation](docs/evidence/phase-7-crosscheck.txt) · [Insights](docs/evidence/phase-7/insights.json) · [Tasks](docs/evidence/phase-7/tasks.json) | Per-worker counts agreed between DynamoDB and CloudWatch. All 14 supervised tasks stopped. Nine returned 0 and five returned 1. Every nonzero exit matched the worker's cumulative failure flag after deliberate corrupt jobs. All emitted shutdown events. |
| [Shutdown plan](docs/evidence/phase-7-zero-plan.txt) · [Apply](docs/evidence/phase-7-zero-apply.txt) · [Final checks](docs/evidence/phase-7-final.txt) · [Drift](docs/evidence/phase-7-drift.txt) | Capacity 0–0. No running, pending or desired tasks. No policies or temporary monitoring. Empty S3 buckets and source queue. 13 DLQ messages including three prior messages. Retained Phase 7 metadata for 7,100 completed jobs and ten failed jobs. No configuration drift. |

**Collection issues resolved.** LT-09 initially timed out after receiving an empty page of log results. The [corrected replay check](docs/evidence/phase-7-recovery.txt) paginated the original events. Temporary nonzero queue counts blocked LT-03 before uploads. The preflight now waits for idle readings. No batch was uploaded twice. All benchmark delay values were zero. These are single-run observations using textured synthetic images.

**Next step.** Phase 8 covers the backend, presigned URL test LT-10 and React interface. The first four checklist items are verified. Item five has working Terraform provisioning. Automated worker deployment through CI remains for Phase 9. No new apply, destroy or large load is authorized by the completed Phase 7 approvals.

## Phase 6 — CloudWatch monitoring and observability

[Open the nine exported AWS charts](docs/evidence/phase-6-charts/index.html) · [Monitoring and viva guide](docs/observability.md) · [Structured events](docs/evidence/phase-6-events.json)

| Evidence | Observed result |
| --- | --- |
| [Python tests](docs/evidence/phase-6-local-tests.txt) · [Terraform tests](docs/evidence/phase-6-terraform-tests.txt) · [Filter samples](docs/evidence/phase-6-filter-checks.txt) | 94 Python tests and 14 Terraform mock runs passed. AWS TestMetricFilter matched one intended event per filter. |
| [Deployment plan](docs/evidence/phase-6-plan.txt) · [Apply](docs/evidence/phase-6-monitor-apply.txt) | 17 additions, two in-place updates, no deletions. One task, classic Container Insights, a three-day performance log group, three metric filters, five alarms, seven saved queries and one dashboard. |
| [Live test](docs/evidence/phase-6-live.txt) | Batch `phase6-c5fd5ccadd05423e90e960da8d6fd48f` peaked at 102 queued messages. One verified worker completed and acknowledged 100 valid uploads. The other two each failed three times, then reached the DLQ and were reconciled to FAILED. Only the 102 test inputs and 100 thumbnails were removed. |
| [Logs Insights and metrics](docs/evidence/phase-6-cloudwatch.json) | Worker `bfbbba3ae31d` averaged 13.76 ms of conversion time with a batch P95 of 32 ms. The two minute buckets contained eight and 92 completions. These figures exclude queue time and network transfers. This was a functional demonstration with synthetic inputs. |
| [CloudWatch acceptance](docs/evidence/phase-6-verify.txt) | All 15 metric series and seven saved queries verified. One-minute CPU and memory averages peaked at 48.36% and 9.96%. One task desired and running. All five alarms entered ALARM during the window, including idle on earlier samples and DLQ on the retained message. Visible DLQ count rose from one to three. |
| [Shutdown plan](docs/evidence/phase-6-zero-plan.txt) · [Apply](docs/evidence/phase-6-zero-apply.txt) | After chart export, the approved update set desired capacity to zero, disabled Container Insights and removed only the dashboard, five alarms and three filters. |
| [Final inventory](docs/evidence/phase-6-final.txt) · [Drift](docs/evidence/phase-6-drift.txt) | No active or pending tasks. Empty buckets and main queue. Three retained DLQ messages, seven saved queries, both log groups at three days. No changes in the final Terraform plan. |

The AWS query list API rejected the initial trailing slash in the name prefix. The verification client now requests the project prefix and checks the group and folder locally. An early preview also correctly rejected incomplete retries. The final verification used the original uploads. A state lock during the drift check delayed the final inventory, which passed after the plan finished.

**Shutdown behavior.** The [worker](worker/worker.py) emitted `worker_stopped` with six failed receipts and returned code 1 as designed when any attempt has failed during its lifetime. The six entries match the two deliberate corrupt fixtures. This exit code alone cannot distinguish controlled shutdown after retries from a new problem.

**Costs and next phase.** The four requested monitoring categories have no ongoing monthly charges in the verified idle configuration. The test itself, remaining log storage and existing stack may incur usage costs. See [cost controls](docs/observability.md#cost-controls). Phase 7 will cover autoscaling and load testing after approval. No scaling policies or large tests were started.

## Phase 5 — Docker, ECR and ECS Fargate

The [container runbook](docs/containers.md) covers the Linux worker, local test, two-stage deployment, cloud demonstration and supervised shutdown. The approved release is `phase5-94e36517389b`. ECR and ECS reported the same manifest digest as Docker.

| Evidence | Verified result |
| --- | --- |
| [Build](docs/evidence/phase-5-build.txt) · [Local Docker](docs/evidence/phase-5-local.txt) | Non-root Linux AMD64 worker processed real S3 and SQS data, committed metadata, acknowledged the receipt and exited 0 on SIGTERM. |
| [ECR apply](docs/evidence/phase-5-ecr-apply.txt) · [Push](docs/evidence/phase-5-push.txt) · [Scan](docs/evidence/phase-5-scan.txt) | Private immutable repository created first. Initial Debian build had 19 high findings. The updated Alpine release returned no reported ECR findings. The earlier image was never deployed and remains in the private registry. |
| [ECS plan](docs/evidence/phase-5-ecs-plan.txt) · [Apply](docs/evidence/phase-5-ecs-apply.txt) | 16 resources added, none changed or destroyed. One fixed worker ran with a public IP, HTTPS egress, no ingress, separate roles and three-day log retention. |
| [Live acceptance](docs/evidence/phase-5-live.txt) · [CloudWatch samples](docs/evidence/phase-5-cloudwatch.json) | First worker completed one upload and the full 100-image batch. After StopTask, ECS launched a different worker that completed the last image. All 102 thumbnails were downloaded and checked. Logs tied each worker to its verified task role and every acknowledgment. |
| [Count-only plan](docs/evidence/phase-5-zero-plan.txt) · [Apply](docs/evidence/phase-5-zero-apply.txt) | The first shutdown preview included a task revision because ECS normalized empty arrays. It was discarded. The corrected plan changed only the desired count from one to zero. |
| [Final checks](docs/evidence/phase-5-final.txt) · [Drift](docs/evidence/phase-5-drift.txt) | Both tasks STOPPED with exit 0. Desired, running and pending all zero. Both buckets and main queue empty. One retained Phase 4 DLQ message. No Terraform drift. |
| [Python tests](docs/evidence/phase-5-local-tests.txt) · [Terraform tests](docs/evidence/phase-5-terraform-tests.txt) | 94 Python tests and ten Terraform mock runs passed. |

**Current state.** The worker is intentionally idle. Running continuously would exceed the account's $5 monthly budget before credits. The two ECR images, metadata, existing AWS stack and short-lived logs remain. No actual bill was measured. The 102-job demonstration batch is `phase5-fcd632f4c1434e0e8b28dc319d6a2a61`. Sample image references are historical after cleanup. There is no autoscaling.

**Next step.** Phase 6 covers CloudWatch dashboards, custom metrics, Logs Insights and alarms. It requires approval to begin. Obtain explicit approval before each further infrastructure apply or destroy.

## Phase 4 — metadata and fault tolerance

Added the [DynamoDB table](terraform/dynamodb.tf), [job state transitions](worker/database.py), [visibility and lease renewals](worker/heartbeat.py), [DLQ reconciler](worker/reconcile.py), conditional S3 writes and [live verification](tests/integration/phase4.py). See the [metadata guide](docs/metadata.md) to query the demonstration batch, inspect failures and explain recovery.

| Evidence | Verified result |
| --- | --- |
| [Plan](docs/evidence/phase-4-plan.txt) · [Apply](docs/evidence/phase-4-apply.txt) · [Drift](docs/evidence/phase-4-drift.txt) | Approved saved plan applied to the verified Mumbai account. One on-demand table added, no changes or deletions, 17 managed Terraform entries, no drift. |
| [Python tests](docs/evidence/phase-4-local-tests.txt) · [Terraform tests](docs/evidence/phase-4-terraform-tests.txt) | 89 Python tests and eight Terraform mock runs passed. |
| [Live AWS log](docs/evidence/phase-4-live.txt) | Event replay left the completed record unchanged. Two different local processes competed for one key. One claim won, heartbeat extended both deadlines, and the duplicate was acknowledged after completion. |
| Recovery | Terminating the worker after S3 PUT left an uncommitted job. A replacement reclaimed the expired lease on attempt two and verified the existing checksum without replacing the JPEG. |
| [Batch index query](docs/evidence/phase-4-batch.json) | Five distinct items, four COMPLETED and one FAILED. The corrupt upload reached RETRYING on attempts 1, 2 and 3. Observing its DLQ event twice left the same terminal record. |
| [Post-test checks](docs/evidence/phase-4-checks.txt) | Both S3 buckets and main queue empty. Five historical items and one visible DLQ message retained for evaluation. Queue visibility is 120 seconds and the normal lease is 60 seconds. |

**Decisions and limits.** Use immutable source keys, deterministic SHA-256 image IDs and create-only JPEG writes. The fixture run used a six-second lease and shorter per-receipt visibility for speed. The saved records now refer to deleted fixtures. The reconciler runs separately and must be started for future terminal updates. No consumer or watcher remains active. No unresolved Phase 4 test failures. The optional repeat-run handling for already retained messages was verified offline.

**Phase boundary.** Phase 4 ran worker processes locally. Phase 5 introduced the cloud-hosted container.

## Phase 3 — local AWS worker

Implemented the [worker](worker/worker.py), [notification parser](worker/queue_service.py), [bounded S3 access](worker/storage_service.py), [PowerShell configuration](terraform/worker-env.ps1) and [live acceptance test](tests/integration/phase3.py). The [worker guide](docs/worker.md) covers setup, permissions, a one-image demonstration, tests, costs and troubleshooting. The existing Mumbai infrastructure was reused without a Terraform apply.

| Verification | Observed result |
| --- | --- |
| [Offline test log](docs/evidence/phase-3-local-tests.txt) | 76 passed, 0 failed. Includes 30 worker checks and all 46 previous cases. |
| [Live AWS log](docs/evidence/phase-3-live.txt) | The first upload used spaces, a plus sign and an accented character. It produced a 300 × 225 JPEG from a 640 × 480 JPEG. The 50-image batch produced 50 acknowledged messages and 50 verified JPEGs. |
| Stopped worker | Three uploads accumulated as visible messages. A fresh worker processed all three and exited. |
| Interrupted worker | Terminated a child after JPEG encoding and before the output PUT. A replacement received the same message ID on attempt 2 after 119.8 seconds, stored the expected JPEG and acknowledged the message. |
| Retry and redrive | A text file and a truncated JPEG both failed validation three times and reached the DLQ. Only the verifier's corrupt-case receives used five-second visibility. No thumbnail was created for either. |
| [Cleanup](docs/evidence/phase-3-cleanup.txt) | Removed 57 originals, 55 thumbnails and the two disposable DLQ fixtures after verification. No worker was left polling. |

**Design decisions.** One poll receives at most one message. All its records must succeed before acknowledgment. The output key hashes the decoded source key. This makes retries repeatable while keeping filenames out of application logs. Structured logs capture worker ID, attempts and timings. The live batch used small synthetic fixtures and measured correctness only.

**Phase boundary.** SQS may redeliver work. Phase 4 adds durable status, conditional claims, lease recovery and visibility extensions. The existing account-wide budget remains active.

## Phase 2 — AWS event delivery

The approved `default` account and `ap-south-1` region were verified through STS before deployment. [Terraform](terraform/) manages two private buckets, two encrypted Standard queues, S3 event delivery, access controls, redrive and an account-wide budget. [The runbook](docs/infrastructure.md) covers setup, names, roles, costs and repeatable checks.

| Evidence | Result |
| --- | --- |
| [Terraform tests](docs/evidence/phase-2-terraform-tests.txt) | Format and validation succeeded. All 7 mock test runs passed. |
| [Python tests](docs/evidence/phase-2-local-tests.txt) | 46 passed, including the 37 Phase 1 cases and nine local integration-script checks. |
| [Terraform apply](docs/evidence/phase-2-apply.txt) | Approved saved plan applied. 16 added, 0 changed, 0 destroyed. Local state lists 16 entries. |
| [Budget](docs/evidence/phase-2-budget.txt) | USD 5 per month, actual spend greater than 80% and 100%. AWS confirmed both email subscriptions. Mail delivery was not exercised. |
| [Live AWS test](docs/evidence/phase-2-live.txt) | S3 probe handled. Correct source bucket and keys for 1 single and 10 batch uploads. No output rule or observed output event. Same message returned after 120.0 seconds. Separate event moved to the DLQ after 3 receives with accelerated per-message timeouts. |
| [Fixture cleanup](docs/evidence/phase-2-cleanup.txt) | Removed 14 test objects and acknowledged the test messages. Both buckets empty. One initially stale in-flight count settled to zero. Both queues reported zero visible, in-flight and delayed. |
| [Drift check](docs/evidence/phase-2-drift.txt) | Fresh Terraform plan returned 0 with no changes. |

**Operational notes.** The budget covers the whole account and cannot prevent charges. Keep the state under `%LOCALAPPDATA%\PixelFlow\dev` private and available for future operations. The saved plan has already been applied. Do not run isolated Phase 2 tests alongside an active consumer. Infrastructure destruction requires separate explicit approval.

## Phase 1 — local processing history

### Implementation

- Initialized a separate Git repository in `pixelflow` and kept the master brief in [PROJECT_SPEC.md](PROJECT_SPEC.md). The adjacent `15/prompt.txt` was left intact.
- Created an isolated Python 3.12.16 environment using uv. Installed Pillow 13.0.0 and pytest 9.2.0. The system's existing Python 3.14 remains available. The local bootstrap utility and virtual environment are ignored by Git.
- Implemented the [bytes-in, bytes-out processor](worker/image_processor.py), [environment configuration](worker/config.py) and [local CLI](worker/__main__.py).
- Added seeded valid and corrupt file generators, automated checks, [setup instructions](README.md) and a [test-by-test demonstration guide](docs/testing.md).

### Verification

| Check on Windows | Observed result |
| --- | --- |
| Dependencies and WebP | `pip check` reported no broken requirements. WebP support was enabled. |
| [Strict pytest run](docs/evidence/phase-1-pytest.txt) | **37 passed, 0 failed** in 11.16 seconds with warnings treated as errors. |
| README test command | **37 passed** in 10.65 seconds. The standalone portrait check also passed. |
| Geometry and metadata | JPEG, PNG, WebP, EXIF rotation, alpha, palette, small and 12 MP cases passed. |
| Local batch | 100 of 100 generated inputs produced decodable proportional JPEGs. All original files were unchanged. |
| Rejections | All five corrupt fixtures returned CLI exit 1. Truncated JPEG produced no output. Unsupported and animated formats, byte and pixel limits, and all three WebP canvas checks passed. |
| Manual demo | Seed 42, first textured JPEG, 800 × 600 and 68,287 bytes → 300 × 225 and 12,110 bytes. Width 160 yielded 160 × 120 and 4,541 bytes. |

These timings include local testing work. They are not pipeline benchmarks. No AWS calls, infrastructure provisioning, integration tests, deployments or cloud load tests were performed.

### Decisions and limitations

- Check 10 MiB and 16 million pixels by default. These are configurable starting values. Peak process memory at deployment size remains unmeasured.
- Process still images only. Preserve stored source dimensions, orient the thumbnail, composite onto white and omit input EXIF.
- Keep all storage and network concerns outside the processor. File outputs use exclusive creation.
- No known failing Phase 1 tests. Fixtures are synthetic and cannot establish real-photo throughput or distributed reliability.
