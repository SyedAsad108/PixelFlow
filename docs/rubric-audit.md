# PixelFlow · Evidence audit

**13 December 2026 · Mumbai · Development stack · Evaluation baseline**

This is the original audit snapshot. The subsequent [Phase 8A update](backend.md) adds local handlers and tests. The live and browser gaps remain open.

[Scorecard](rubric-scorecard.md) · [Ordered remediation plan](remediation-plan.md) · [Supplied 70-mark brief](evaluation-brief.md) · [Original project specification](../PROJECT_SPEC.md)

## Verdict

The five mandatory requirements have four verified outcomes and a partially complete fifth. The S3 → SQS → Fargate → S3 path, DynamoDB records and automatic task scaling have strong direct-upload evidence. Terraform manages the deployed stack. The worker was built and pushed from the workstation. **No commit, Actions run, OIDC deployment or verified rollback exists in the local project evidence.** The React and API paths also remain open. Keep the working pipeline and add those missing boundaries.

The new rubric supplies the maxima missing from the original specification. Its stricter remote-state requirement supersedes the earlier single-developer exception. Its individual approval rule supersedes earlier grouped permissions. Previous approvals are exhausted. This review used read-only AWS inspection, a refresh plan, local analysis and archived measurements. There was no deployment, state migration, destructive operation, new live workload or paid fault experiment.

### Evidence trail

| ID | Primary evidence | What it establishes and where it stops |
| --- | --- | --- |
| E1 | [Repository](../README.md) · [progress](../PROGRESS.md) · [Git and secret scan](evidence/audit-20261213-secrets.txt) | Local source and history before remediation. No associated remote or committed tree was available to audit. External repositories and GitHub settings were not assumed. |
| E2 | [Read-only AWS inspection](evidence/audit-20261213-aws.txt) · [state addresses](evidence/audit-20261213-resources.txt) · [refresh plan](evidence/audit-20261213-drift.txt) | Region, resource configuration, zero capacity, and tracked drift. A clean plan cannot detect every untracked resource, ignored field or action outside this stack. |
| E3 | [Python and Ruff](evidence/audit-20261213-local.txt) · [Terraform](evidence/audit-20261213-terraform.txt) · [isolated local copy](evidence/audit-20261213-clean-local.txt) | 101 Python tests, 17 mocked Terraform runs, validation and formatting. Fresh dependencies in a temporary snapshot exercise local reproduction. No claim of a clean Git checkout or independent AWS recreation. |
| E4 | [Routing](evidence/phase-2-live.txt) · [worker](evidence/phase-3-live.txt) · [crash, claims and replay](evidence/phase-4-live.txt) · [job samples](evidence/phase-4-batch.json) | Real service checks including quiet output queue, lease reclaim and redrive. The hard process termination used a local worker. |
| E5 | [Task replacement and decoded outputs](evidence/phase-5-live.txt) · [initial scan](evidence/phase-5-initial-scan.txt) · [current release scan](evidence/phase-7-scan.txt) | ECS output checks and point-in-time ECR findings for distinct images. Phase 5 decoded 102 outputs. Phase 7 verified keys and job rows for its larger runs. |
| E6 | [CloudWatch events](evidence/phase-6-events.json) · [alarms and queries](evidence/phase-6-cloudwatch.json) · [chart exports](evidence/phase-6-charts/index.html) | Real charts and transitions while enabled. Neither an independent alarm test nor proof of notification receipt. |
| E7 | [Offline measurements](evidence/phase-7/index.html) · [raw metrics](evidence/phase-7/cloudwatch.json) · [policies](evidence/phase-7/policies.json) · [task outcomes](evidence/phase-7/tasks.json) · [final inventory](evidence/phase-7-final.txt) | One trial per workload, with live policy decisions and supervised shutdown. No repeated-trial distribution. |
| E8 | [Independent audit script](../scripts/audit_evidence.py) · [results](evidence/audit-20261213-integrity.txt) | 157 historical evidence files fingerprinted. Recomputed identities, terminal counts, worker totals against Logs Insights, nearest-rank percentiles, elapsed times, replay IDs and scaling steps. The fingerprint detects subsequent byte changes. It cannot prove original collection provenance. |
| E9 | [Budget readback](evidence/phase-2-budget.txt) · [direct dependencies](evidence/audit-20261213-dependencies.txt) · [security review](security-review.md) | Threshold configuration, limited scan scope, findings and verification work. No receipt or billing assumption. |

The review covered the complete specification and user rubric, README, dated progress, deployment and testing guides, Terraform including mock tests, worker, integration and unit tests, load tools, CSV/JSON results, service logs, archived images and Git candidate files. Ignored credentials, local environment internals, raw state secrets and unrelated account data were excluded.

## C1

### Problem understanding and architecture · 8 marks

| Factor | Existing implementation and evidence | Gap and proposed work | Acceptance test and retained evidence |
| --- | --- | --- | --- |
| C1.1 Problem and requirements | [Specification §3](../PROJECT_SPEC.md) and README map all five requirements. | Separate core service acceptance from the browser and CI delivery goals. | For one image, explain each asynchronous boundary, who retries and when success is committed. Keep an annotated trace keyed by one image ID. |
| C1.2 Diagram and data flow | README shows the worker path, DLQ reconciler and scaling. | Extend the [design review](architecture-review.md) to a rendered submission diagram with deployed versus planned boundaries, upload initiation, presigned PUT/GET, polling and retrieval. | Walk one valid and one corrupt request through the drawing. Check every arrow against a route, event, log or policy. Keep editable source and rendered diagram tied to a release SHA. |
| C1.3 VPC, AZs and network | [Network](../terraform/network.tf) and E2 show two public subnets, an internet gateway and 443 egress. | No private subnet or endpoint in today's stack. Preserve the inexpensive teaching network and document the private alternative and its cost. | Compare subnet IDs, routes, ENI assignments and security-group rules with the drawing. Check no inbound rules, no NAT and no unlabelled private resources. Keep redacted network inventory. |
| C1.4 Identity and trust | [Roles](../terraform/iam.tf) split image pull/logging from application access. | Show S3→SQS conditions, local operator, separate API roles, GitHub trust and explicit privilege limits. | Trace every allowed call to one principal, action, ARN and condition. Save the policy matrix and rejected cross-resource tests. |
| C1.5 Availability, scaling and recovery | E4, E5, E7 show redelivery, duplicate handling, replacement and 1–5 scaling. | Two eligible AZs do not guarantee two live replicas. Document idle, one-task, AZ, ECR, DynamoDB and monitoring failure modes. | Match a failure to each signal, repair and limitation. Retain replacement timeline, lease trace and both automatic histories. Label any AZ scenario as a design review until exercised. |
| C1.6 Pillars and trade-offs | Technical rationale is distributed across runbooks. | Maintain six-pillar review and decisions on networking, delivery, state, deployment and cost. | Each pillar must cite a control, measurable outcome, risk and next improvement. Record accepted decisions and rejected options. |

## C2

### Correct AWS service implementation · 12 marks

| Factor | Existing implementation and evidence | Gap and proposed work | Acceptance test and retained evidence |
| --- | --- | --- | --- |
| C2.1 S3 event, Standard SQS and recursion | [Input-only notification](../terraform/s3.tf), [queue policy](../terraform/sqs.tf), E2, E4. One input rule and no output rules. | Keep distinct buckets. The input rule covers every created object. Limit signers to immutable upload keys. | On an isolated approved setup, upload one input, match bucket/key/event, write one output-only object and check no output route and no follow-up job. Save both configurations and receipt IDs with handles removed. |
| C2.2 Retry and DLQ | 20 s long polls, 120 s visibility, three receives, four-day source and 14-day DLQ retention. [Heartbeat](../worker/heartbeat.py) extends receipt and lease. LT-08 has 30 failures on ten files. | [Reconciliation](../worker/reconcile.py) needs an operator. Without it, an exhausted item can stay RETRYING. Design an idempotent managed observer with bounded inspection and quarantine evidence. | Force one invalid file. Only a matching DLQ event makes it FAILED. Observe twice, preserve original completion, verify retry count and DLQ evidence without a laptop process. |
| C2.3 ECR, Fargate, IAM and network | Digest-pinned [task](../terraform/ecs.tf), E2, E5 and E7. ECR image matches current revision. | Require positive verification even after a zero-task period. Preserve role and image checks. | One live task must identify the correct role, digest and subnet. A valid landscape upload must yield a decodable proportional JPEG, matching metadata and one acknowledged receipt. Keep an anonymized trace. |
| C2.4 Metadata, ordering and deduplication | [Job store](../worker/database.py), [conditional storage](../worker/storage_service.py), E4 and [LT-09](evidence/phase-7/LT-01/duplicate-events.json). Image ID is SHA-256 of the exact S3 key. | An API-generated independent UUID as imageId would split jobs. The existing GSI indexes batch, with no owner-scoped gallery index. | Create PENDING with the same key hash. Race two claims, replay after completion, test stale token and changed ETag. One stable row, one output checksum, no duplicate logical job. Save before/after records. |
| C2.5 Recovery and scale | [LT-07](evidence/phase-7/LT-07/result.json) covers protected StopTask and replacement. E4 covers abrupt exit after PUT. Two automatic runs have five distinct workers. | StopTask allowed graceful shutdown. Avoid claiming that ECS lost and redelivered that specific job. | Rehearse a separate failure between PUT and commit on an isolated test worker. Verify renewed visibility, eventual reclaim after expiry, checksum reuse and one terminal item. Preserve timestamps. |
| C2.6 Browser to thumbnail | Direct S3 tests only. No frontend, backend, API Gateway, Lambda or CORS configuration. | Implement Phase 8 per [acceptance contract](remediation-plan.md#application-contract). Handle expired URLs, abandoned uploads and missing historical objects. | Trace one browser upload and download, then LT-10 under separate approval. Match browser and server IDs, S3 events, worker acknowledgments, DynamoDB and decoded JPEGs. Keep a sanitized network trace and batch report. |

## C3

### Infrastructure as Code and automation · 10 marks

| Factor | Verified baseline | Missing control and proposed improvement | Acceptance test and evidence |
| --- | --- | --- | --- |
| C3.1 Full inventory | E2 lists **43 managed addresses and two data sources**. See [inventory](#inventory). Transient monitoring and scaling resources are purposely absent when idle. | Reconcile all project-tagged resources and untaggable settings, including resources managed outside normal state such as service-linked roles. | Compare a per-service readback with state and tag inventory. Classify each managed, temporary, service-owned, shared or orphaned. Keep a redacted diff. Never infer an empty account from a clean plan. |
| C3.2 Parameterization and modules | One root split by service, named environments, provider lock, tags, inputs, outputs and account guard. No reusable modules or separate demo configuration. | Extract cohesive units only where reused. Use explicit moved addresses, isolated state keys and environment tests. Validate lease/visibility together. | Test both environment plans. A structural refactor must show zero unexpected replacements. Reject crossed account/region, identical state keys, disabled SQS encryption and visibility ≤ lease. Save tests and both plans. |
| C3.3 State | [Local backend](../terraform/versions.tf) and [session helper](../terraform/session.ps1) keep state outside OneDrive. | Secure remote versioned state with encryption, public block, HTTPS and native lockfile. Separate backend bootstrap from migration. | In an isolated backend verify concurrent lock rejection, denied unrelated access, recovery of a prior version and no drift after an approved migration. Keep redacted lineage, serial and counts. Do not upload raw state as evidence. |
| C3.4 Dependencies and lifecycle | ECR lookup requires an existing tag. [Bootstrap procedure](containers.md#bootstrap-and-release) targets ECR first. Scaling owns desired count. Terraform currently owns the task revision. | Fresh environments need a tested release sequence and a single future revision owner. No automated bootstrap from a clone. | From clean source provision repository first, publish a verified image, deploy service, test one image and require a second plan with exit 0. Retain digest and revision. Repeat after a CI release without reverting it. |
| C3.5 Validation, drift and destruction | E2/E3 show clean plans and mock tests. [Shutdown](evidence/phase-7-zero-apply.txt) removed temporary resources only. | No independent cloud recreation or full destroy record. Add controlled teardown and drift reporting. | In a separate approved environment, save inventory, provision, exercise and request a separate destroy approval. Verify zero project leftovers by service, then prove recreation. Keep state listing, plan, output and residual-cost check. |

### Inventory

| Managed group | Count | Coverage and audit boundary |
| --- | ---: | --- |
| S3 | 11 | Two buckets, two public blocks, two ownership controls, two encryption settings, two HTTPS policies, one notification. Browser CORS absent. |
| SQS | 4 | Main and dead-letter queues, source policy and redrive allow policy. Redrive is embedded in the main queue. |
| Networking | 8 | VPC, gateway, two subnets, route table, two associations and security group. |
| Compute and scaling | 5 | ECR repository, ECS cluster, task definition, service and dormant scaling target. Running tasks and ENIs are service-managed. |
| IAM | 4 | Two roles and two inline policies. No deployed API or GitHub trust managed here. |
| CloudWatch | 9 | Two log groups and seven saved queries. A dashboard, five alarms and three metric filters are conditional. Two more scaling policies exist in auto mode. |
| Data and billing | 2 | One DynamoDB table with embedded batch GSI and one monthly budget with two thresholds. |
| Data sources | 2 additional | Available AZs and published image lookup. Excluded from 43. |

## C4

### CI/CD and deployment strategy · 10 marks

**Phase 9B update.** The rows below preserve the initial audit. The [updated assessment](rubric-scorecard.md) records four verified internal checkpoints, including the [Phase 9B pull request trigger](https://github.com/SyedAsad108/PixelFlow/actions/runs/49096209311). [GitHub CI](https://github.com/SyedAsad108/PixelFlow/actions/runs/49092600056) passed on main. [Deployment proof](live-deployment-demo.md) and live recovery remain pending.

| Factor | Existing implementation and evidence | Missing work | Acceptance test and retained evidence |
| --- | --- | --- | --- |
| C4.1 Trigger and quality gates | E1, E3, E5. Local commands exist. No Actions workflow or configured remote. | On PR and approved push run Python, image and isolated integration tests, lint, frontend checks, Terraform init without backend, format, validate, mock tests and security gates. | A failing assertion must block publish and deploy. A fork PR must have no AWS identity or write token. Save run URLs, event, SHA, job outcomes and proof of unchanged ECS revision. |
| C4.2 Artifact and authentication | Manual ECR push, scan and immutable tags. | Build once for linux/amd64. Pin actions, scan the exact artifact, generate SBOM, use protected GitHub OIDC and publish by commit SHA. | Reject untrusted subjects. Assert local and registry artifact match, scan completed, digest in task definition equals deployed digest. Save sanitized STS identity, provenance, scan and ECR manifest. |
| C4.3 Rollout | [ECS](../terraform/ecs.tf) already has rolling 100/200 and circuit breaker rollback. No CI registration, revision retention or Terraform handoff. | Capture previous ACTIVE revision, retain image, serialize deploys and register an allowlisted task definition. [Release design](remediation-plan.md#release-contract). | Approved change from 300 to 150 updates the effective environment and image. Verify a fresh 600×400 fixture becomes 150×100, service stable and running. Retain before/after task descriptions and zero-reversion plan. |
| C4.4 Verification and rollback | LT-07 is task replacement within one revision. | Handle deployment timeout, circuit-breaker rollback and independent application check failure. Avoid false success with zero tasks or old tasks. | Deliberately fail the verifier after a stable candidate. Prove automatic restoration to captured ARN and digest, fresh known-good output and failed workflow conclusion. Collect deployment IDs, time to recovery and rollback logs. |

## C5

### Security and DevSecOps · 8 marks

| Factor | Existing implementation and evidence | Gap and mitigation | Acceptance test and retained evidence |
| --- | --- | --- | --- |
| C5.1 Permissions | E2, E9. Separate ECS trust and narrow application policy. | No API, deployment role or managed terminal observer. Review source wildcard, task protection and operator permissions. | Generate allow/deny matrix for every role. Deny unrelated tables, buckets, queues, passing a third role, changing IAM or changing a different service. Save policy simulation and approved isolated tests. |
| C5.2 Data and network | E2 verifies public block, encryption and no inbound worker rule. | No explicit non-TLS denial on the queues. No owner checks at a browser boundary. Guard against confused deputies, URL sharing and direct replay. | Test policy evaluation for insecure transport without transmitting credentials, valid service delivery, unsigned S3 reads, wrong user, altered checksum and expired URLs. Expect denial except authorized delivery. |
| C5.3 Runtime and secrets | [Container guide](containers.md), E1, E5. Non-root, dropped capabilities, read-only root. | No commit history to scan. Image and direct-dependency checks are snapshots. Implement continuous scans and short-lived access. | Verify UID and failed root write locally, scan full history after first commit, lock transitive packages and require scan completion. Keep redacted outputs and risk owner/expiry for exceptions. |
| C5.4 Threats and IaC | [Checkov](evidence/audit-20261213-iac-final.txt) 69 pass, 20 fail, 0 skipped. | See [threat model and all findings](security-review.md). Resolve unsafe defaults, test controls, review cost-driven deviations. | Run pinned tools against source and sanitized evaluated configuration in isolation. Zero unreviewed failures and no unexplained regressions. Save full policy results and negative tests. |

## C6

### Monitoring, logging and reliability · 7 marks

| Factor | Existing implementation and evidence | Gap and mitigation | Acceptance test and retained evidence |
| --- | --- | --- | --- |
| C6.1 Correlation and metrics | E6–E8 show JSON events, processing P95, throughput, queue depth/age, ECS CPU/memory and task counts, errors and DLQ. | Show terminal failure rate separately from failed attempts. Add end-to-end P95 and visible observation timestamps. Avoid per-image metric dimensions. | Recompute each chart from source over the identical UTC range and period. LT-08 has 10 / 1,010 terminal failures (0.9901%) and 30 failed attempts. Empty denominator displays no data. Keep query results and annotated charts. |
| C6.2 Alarms and notifications | E6 shows backlog and age cycles under shared load. Errors and DLQ lack observed recovery. Idle lacks a complete independent cycle. E7 captures scaling actions. | No alert delivery path. Test each alarm as described below with a confirmed restricted subscriber. | Retain metric data, threshold, state reason, alarm history, action record and redacted received notification timestamps, plus operator response. A configured action alone fails this test. |
| C6.3 Health and replacement | E5 and E7 prove replacement. No container health check in revision 2. Five of 14 stopped tasks exited 1 after deliberate bad inputs. | Separate expected job failures from fatal worker exit. Add a local progress heartbeat with long-poll and busy-work allowance. | Healthy while idle and during a long valid image. Corrupt job then graceful termination exits 0. Deadlocked loop becomes unhealthy within the specified grace bound. ECS replaces it and a new canary completes. Save events and exit reasons. |

#### Independent alarm tests

Use a dedicated disposable test environment, no production queue manipulations and no simulated alarm states as live proof. Isolate the alarm under test and disable scaling side effects there. Start from measured OK. Require ALARM and subsequent OK with real recovery datapoints. Confirm the expected notification for both transitions. Record all missing-data intervals.

| Alarm | Breach | Recovery |
| --- | --- | --- |
| Backlog | Hold 51 messages for one 60 s maximum sample. | Drain below 51 and observe a fresh non-breaching period. |
| Age | Hold one valid message until eligible oldest age reaches 120 s. | Complete it, then show a younger canary below threshold. |
| Errors | Record two controlled failure attempts in the same UTC minute. | Produce a known zero-error minute. Add explicit zeros if sparse filters only produce missing data. |
| DLQ | Redrive one exhausted fixture into an initially empty test DLQ. | Archive the matching ID, then remove only the approved disposable fixture. Observe depth zero. |
| Idle | From a busy baseline, show three complete minutes of zero visible plus in-flight messages. | Introduce one pending job and observe OK. Test a missing series separately and verify no unsafe scale-in. |

The last Phase 7 CloudWatch samples saw only the prior DLQ baseline of three. The service readback saw thirteen. Wait for publication after redrive before closing the next capture. Never empty the development DLQ to force an alarm reset.

## C7

### Cost awareness and hygiene · 3 marks

| Factor | Existing implementation and evidence | Gap and mitigation | Acceptance test and retained evidence |
| --- | --- | --- | --- |
| C7.1 Cost and sizing | [Cost model](autoscaling.md#cost-model), [monitoring](observability.md#cost-controls) and E7 give measured workload and estimated rates. | No saved AWS Pricing Calculator estimate. Include idle, supervised, always-on and private-network scenarios. | Export dated Mumbai quantities, rates, assumptions and exclusions. Reconcile one run to task-seconds, public IP-hours, request counts, log bytes, stored GB-months and later billing. Explain differences. |
| C7.2 Guardrails | E9 shows $5 actual spend alerts at $4 and $5. Terraform sets default tags. | Verify recipient configuration and tag exceptions. Alerts do not stop charges. | Compare all taggable resources against declared keys. Record missing tags, service limitations, alert subscription and any genuine receipt with private data hidden. Never spend to trigger an alert. |
| C7.3 Cleanup | E2 and E7 show idle stack, empty buckets and source, retained metadata, DLQ and three ECR images. | No complete destruction rehearsal or post-evaluation evidence. Add manifest-scoped cleanup with dry run. | Reject wrong account, region, environment, foreign keys or active jobs. Compare before/after resources, alarms, filters, targets, storage and application endpoints. Require an approved destruction plan and follow-up cost check. |

**Sizing.** At 730 hours the current 0.25 vCPU / 512 MiB task and IP cost about $13.12 for one or $65.58 for five before service usage. Continuous demonstration monitoring can add about $15.90 ($3 dashboard + $0.60 alarms + $0.90 filters' active series + illustrative $11.40 classic Insights) plus logs. One always-on worker with this illustration is about $29.02/month before requests. Idle compute, IP and these temporary monitoring components currently have zero ongoing run rate. Retained images total 0.1631 decimal GB before deduplication, about $0.016/month at [ECR's storage rate](https://aws.amazon.com/ecr/pricing/). Stored logs, table data and API usage can add charges. All figures exclude credits and taxes. The $5 budget makes always-on capacity inappropriate.

Observed minute CPU approached 99.92% while memory reached about 10.71% in the captured series. This workload can saturate the smallest CPU allocation. Keep today's shape pending larger decoded pixel tests. Compare 0.5 vCPU / 1 GiB against the baseline on identical bytes, using tail latency, throttling, peak memory and dollars per completed job. The [1,000-image estimates](evidence/phase-7/summary.csv) were $0.02273, $0.02268 and $0.02306 in one, automatic and five modes respectively. These are marginal estimates excluding warm-up and post-drain time. Their tiny differences cannot establish a cheapest strategy.

## C8

### Documentation and version control · 5 marks

| Factor | Existing implementation and evidence | Gap and improvement | Acceptance test and retained evidence |
| --- | --- | --- | --- |
| C8.1 Operator documentation | README, [infrastructure](infrastructure.md), [tests](testing.md), [worker](worker.md), [metadata](metadata.md), [containers](containers.md), [monitoring](observability.md), [loads](autoscaling.md) and [benchmarks](benchmark-results.md). | Add one versioned path through setup, API/OpenAPI, UI, CI, IAM, cost, troubleshooting, demo shutdown and final destruction. Correct superseded local-state assumptions. | A second reader follows the guide from clone, diagnoses one expired URL, idle service and delayed metric, runs tests and can identify each cost gate. Save command transcript, link report and reviewer notes. |
| C8.2 Git provenance | E1 shows an unborn main branch. Ignore rules protect ordinary state, plans and environment files. | Review candidates for private details and generated files, agree repository visibility, create honest baseline and focused subsequent commits on short branches. | Verify first clean clone, tracked lockfiles and audit hashes. Inspect history, PR review and branch rules. Scan all revisions and reject committed credentials, raw state, private variables, samples or generated dependencies. No retroactive history. |

## C9

### Demonstration and viva · 7 marks

| Factor | Current evidence | Gap and improvement | Acceptance test and retained evidence |
| --- | --- | --- | --- |
| C9.1 Sixteen steps | E4–E8 support direct-upload operations and failure examples. | [Rehearsal sequence](remediation-plan.md#demonstration) requires working UI, live release, rollback and final cleanup. | Rehearse all 16 steps with a single timeline, IDs and receipts. Label historical fallback evidence. Record durations, failed steps, corrections and redacted screen capture. |
| C9.2 Individual understanding | Existing guides explain worker and monitoring concepts. The audit adds [33 practice questions and answers](viva-practice.md). | Practice explanations without scripts and record individual performance. | Student draws the flow from memory, diagnoses an unseen failure, explains each security and cost decision and defends the measurements. Record questions, follow-ups, missed concepts and retest outcomes. |

**Verification after local hygiene.** [Ruff, 101 tests, integrity and report comparison](evidence/audit-20261213-final.txt) passed. The test import, variable name and chart helper changed. The offline HTML, JSON and CSV regenerated byte-identically in a temporary copy. No historical experiment was rewritten.
