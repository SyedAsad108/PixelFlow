# PixelFlow · Prioritized remediation plan

**13 December 2026 · Audit and Phase 8A–8B local tests complete.** [Scorecard](rubric-scorecard.md) · [Factor-by-factor tests](rubric-audit.md) · [Project specification](../PROJECT_SPEC.md) · [New rubric](evaluation-brief.md)

[Phase 8A local implementation](backend.md) passed [149 tests](evidence/phase-8a-local.txt). [Phase 8B](frontend.md) passed [11 Chrome tests](evidence/phase-8b-local.txt) with local fixtures and intercepted API calls. The next technical milestone is Phase 8C. The source-control baseline remains open. Git publication and AWS deployment remain separate decisions.

The main submission risk is the combination of no Git history, no automated release and no authenticated end-to-end path. Preserve the measured worker behavior. Close these gaps before spending on faster scaling or additional infrastructure. This roadmap authorizes no AWS changes.

## Work sequence

Each row is independently reviewable. A cloud milestone can involve several decisions. Present **one specific operation at a time**. Each implementation step ends with a file list, tests, evidence, remaining limitations and a dated progress entry.

| Order | Gap and dependency | Proposed change and files | Exit condition |
| --- | --- | --- | --- |
| 0 · Done locally | Evidence integrity and failing lint | Audit script, archive Git attributes, reports, lint fixes in test and report helper. | [Verification log](evidence/audit-20261213-final.txt). Re-run before each evidence release. |
| 1 · P0 | No source baseline. Blocks independent reproduction and C4. | Review all candidate files, scan secrets and personal details, identify repository owner and visibility. With authorization commit the truthful current baseline. Keep generated samples, raw account data, plans and state out. | A clean checkout passes E3 and E8. Record the first SHA. Use short focused branches and reviewed PRs. No reconstructed history. |
| 2 · P0 · 8A | Signing and identity must match worker registration. Local only. | Add backend Python handlers, OpenAPI, fixtures and API contract tests. Share pure key validation and identity logic. Test pre-registration compatibility before modifying the worker. | All routes and error cases below pass locally using fake identity, deterministic time, mocked AWS and an isolated DB integration suite. No credentials or frontend dependency required. |
| 3 · P0 · 8B | Missing browser experience. Depends on 8A fixtures. | React, TypeScript, Vite and Tailwind client, typed API adapter and browser tests under frontend/. | Keyboard and mobile journeys, upload progress, page reload, download, pagination, errors, expired URL, stale telemetry and denied access work against local fixtures. Record a clearly labelled local video or screenshots. |
| 4 · P0 · 8C | Reproducibility, security and operations before rollout. | Prepare isolated Terraform roots/configs for backend bootstrap and dev/demo. Add API Gateway, Lambda, auth, CORS, owner index, DLQ observer, health and alarm changes in reviewable increments. Add environment guards and policy tests. | Pass formatting, mocks, validation, access-denial tests, static review and plan inspection. Show a separate migration proposal before changing state. No forced replacement of the worker during structural changes. |
| 5 · P0 · 8D | Live interface, reliability and LT-10 unproven. | After separately approved provisioning, test one valid and one corrupt journey, restart browser, verify expiry, check AWS dashboard data. Run LT-10 only on its own approval. | C2, C5 and C6 acceptance artifacts and reconciled LT-10. Close admission, export evidence, request a fresh idle plan approval and verify zero workers. |
| 6 · P0 · 9A | No CI or release owner. Requires authorized source control. | Implement executable Actions workflows, release scripts and tests. Add Terraform for OIDC, IAM and revision handoff. Use no deployment credentials in PR checks. | Local workflow validation, simulated passing/failing verifiers and rollback tests, then real passing and failing GitHub checks. No publish on failure. |
| 7 · P0 · 9B | Real delivery and rollback missing. | After individual approvals demonstrate protected release and separate intentional verification failure. Use the release contract below. | Recorded workflow URLs, digest, ARN, canaries, retained working revision, automatic recovery, stable active task, subsequent clean plan and verified idle. Documentation alone earns no release credit. |
| 8 · P1 | Independent operations and benchmark evidence. | Add bounded alarm fixtures, health fault test, repeated-trial runner and cost reconciliation. Freeze code and dataset before measurements. | All five independent cycles and actual delivery, repeated comparisons, full-session costs and saved Pricing Calculator export. See [C6–C7](rubric-audit.md#c6). |
| 9 · P1 | No clean cloud rebuild or verified teardown. | Provision an isolated demo from an authorized clean clone, exercise it, destroy only that environment after separate approval and demonstrate recreation. | Service-by-service inventories, clean plans, functioning canary before and after, no orphaned assets. Never use existing dev as a disposable rehearsal. |
| 10 · P1 · Final | Submission and personal understanding. | Update diagram, README, troubleshooting, security exceptions, cost export, API and CI guides. Conduct the timed rehearsal and independent viva. | All scorecard checks have linked evidence. After evaluation export artifacts and individually approve each cleanup operation. Confirm final deletion of project-owned resources and disposition of protected state. |

## Application contract

Proposed for local review first. Use Python 3.12, boto3, pytest, a local AWS test double and schema validation. Use a hosted sign-in flow with short-lived tokens, API Gateway JWT verification and owner checks derived from the verified subject. Do not put a shared API secret in React. The operator role is separate. Include a local fixture issuer only in tests. Document the exact identity provider, costs and Terraform dependencies before deployment.

| Interface | Positive contract | Boundary and failure tests |
| --- | --- | --- |
| POST /images/upload-url | Return 201 with job ID, batch ID, expiry, signed headers and a short-lived PUT URL. Generate uploads/{batch}/{unique-file} server-side. Write PENDING with SHA-256 of the exact UTF-8 key, source bucket and key, owner, creation time, sanitized display name and zero attempts. | Reject invalid MIME, suffix, path, checksum or size outside 1–26,214,400 bytes. Enforce quota and idempotent reservation. Verify the actual signed request constrains size, checksum and first write in target browsers. Test substitution, replay, expiration and CORS preflight. Validate bytes again in the worker. |
| POST /uploads and POST /uploads/batch | Preserve original brief via shared single-upload handler and bounded chunks, proposed maximum 25 per request. Use one owned batch across chunks. | Reject excessive counts, mixed ownership and invalid inputs. Recover after a partial response without duplicate jobs. Reserve only the next bounded chunk. |
| GET /images and GET /images/{id} | Paginated owner index and strongly consistent base detail. Expose allowlisted status, dimensions, sizes, timing, attempts and safe failure reasons. | Two users cannot read each other's data. Reject tampered cursor. No table scan. Hide ownerless historic rows. Index lag must not regress terminal UI state. |
| GET /images/{id}/thumbnail | Return 200 and a short-lived signed GET only after owner, completion and object checks. | 401 for unauthenticated, 404 for missing/foreign, 409 while unfinished and 410 for expired artifacts. Refresh an expired download link once. Never persist presigned URLs. |
| GET /batches/{batchId} and GET /failures | Authorized paginated results with persistent state totals. | Reconcile every page. A redrive must result in one terminal failure. Handle missing upload after expiry separately, so abandoned URLs do not count as worker failures. |
| GET /metrics and GET /health | Operator-only actual queue, task, CPU, memory, errors, throughput and scaling history with source times. Minimal health response without resource identifiers. | Deny ordinary users metrics. No invented zeros for stale data. Distinguish healthy API, suspended admission, unavailable downstream and failed worker. Validate 429 and bounded backoff. |

The current worker accepts a pre-existing matching row but rejects a different key or bucket. Test existing owner metadata survives claim, completion and duplicate replay. Use a sparse owner/time index with a unique sort tie-breaker. Authorize the batch before querying its index. Bind pagination to the authenticated subject. Compare browser-sent length with the signed requirement before declaring PUT signing secure.

**Failure handling.** Use a separate demo DLQ for automated processing trials. Preserve failed event IDs and sanitized evidence durably before acknowledgement. Reuse conditional reconciliation for expired or unowned claims. Retry transient failures and quarantine unknown records. Test duplicate delivery, an active lease, already completed work and a crash between status update and acknowledgement. Never attach a consuming trigger to the existing retained DLQ without a specific disposition decision.

**Six views.** Overview, upload, gallery with detail, monitoring, failures, and read-only benchmark comparisons. Display upload progress separately from processing, render empty/loading/error states and stop polling on terminal status. Support keyboard navigation, narrow screens and refresh during processing. Show the original from a safe local preview or authorized read. Do not start load tests via a public button.

**LT-10.** Use the real browser, authenticated signer and direct S3 PUTs for 1,000 known valid images. Record selection, reservation, upload, event, claim, terminal status and first successful thumbnail retrieval. Match all 1,000 IDs and checksum manifest to owned DynamoDB jobs and decodable proportional JPEGs. Fail on missing, duplicated or foreign results. Count upload and retrieval failures separately. Compare a restricted dashboard with live AWS telemetry. Save sanitized browser traces, no signed URLs, before manifest-scoped cleanup. Keep invalid fixtures in a separate small test.

## State and release prerequisites

1. Test a backend bootstrap root independently. Require a dedicated private, versioned and encrypted S3 bucket, restrictive policy, HTTPS, native [S3 lockfile](https://developer.hashicorp.com/terraform/language/backend/s3) and a compatible Terraform minimum version. Separate state keys, roles and configuration for dev/demo. Permit lock deletion only on the lock object. Keep state and historical versions away from the release role.
2. Present a bootstrap plan. A later **separate migration decision** must cover exclusive access, encrypted backup, lineage, serial, recovery, lock contention, stale credentials and a no-change follow-up plan. Stop if the state is unexpected. Do not migrate as part of a normal application apply.
3. Split only coherent reusable modules, use moved blocks and preserve existing names. Provision the registry independently before image lookup. Keep account-wide budget ownership singular. Reject cross-account, wrong-region and environment collisions before writing.
4. From a clean authenticated environment, verify backend lock exclusion, provider lock, bootstrap, digest lookup, service, canary and no-op replan. A scheduled or manual read-only drift report must distinguish clean (0), error (1) and differences (2). Reconcile ignored fields separately. Verify a disposable teardown independently of dev.

## Release contract

```mermaid
flowchart LR
  P["PR or push"] --> Q["Tests · lint · Terraform · scans"]
  Q --> B["Build once · scan · SBOM"]
  B --> G{"Approved SHA and environment?"}
  G -->|No| N["No AWS write"]
  G -->|Yes| O["OIDC · ECR SHA tag and digest"]
  O --> R["Save previous ARN · register revision"]
  R --> S["Rolling update · check running digest"]
  S --> V{"Fresh thumbnail verified?"}
  V -->|Yes| A["Archive evidence · drift check"]
  V -->|No| F["Restore previous ARN · verify · fail run"]
```

- PRs get read-only source access. Pin actions by commit. No role on forks. Protected approved pushes use a dedicated environment and short-lived OIDC token. Require review of the specific release, account, service, SHA, digest strategy and fallback. Serialize deployments per environment without cancelling in-flight rollback. No automatic Terraform apply.
- Terraform owns infrastructure, permissions, network and the approved template. Scaling owns desired count. Propose CI ownership of the service revision after explicit handoff. Retain the previous active revision and image. Prevent Terraform from deregistering the rollback target. Compare the active revision to a signed or reviewed release manifest to detect unauthorized changes even when ignoring the service revision. Never ignore the entire service.
- Current task environment overrides both thumbnail bounds with 300. For the original demonstration change the worker release and both effective bounds to 150. Reject edits to unrelated settings. Verify a new input, because an old key can short-circuit as a duplicate. Require nonzero healthy tasks, no old primary deployment, matching running image digest, expected dimensions and matching worker logs.
- Fail closed on an unexpected current revision, missing prior revision, timeout, stale writer or failed verifier. Restore only the recorded working ARN on an authorized failure path. If ECS already restored it, verify that result. If recovery fails, stop and escalate with the last known state. Exercise the controlled negative canary without corrupting user data.
- Select rolling ECS for a pull-only service. [CodeDeploy blue/green](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/deployment-type-bluegreen.html) uses a load balancer and two target groups. HTTP traffic shifting cannot route SQS receipts between consumers. An isolated queue and canary provide a more meaningful check. Revisit with a listener-based service.

## Benchmark investigation

From the independent [recomputation](evidence/audit-20261213-integrity.txt) and [measurements](benchmark-results.md), the single worker needed 234.160 s, automatic 194.409 s and five ready workers 47.927 s. In LT-04, 158.731 s elapsed to the alarm, 0.172 s to the policy action and 23.561 s more to the first higher running sample. That left about 11.94 s until last completion. Four added workers finished 152 jobs. LT-06 took 220.878 + 0.150 + 23.029 s to a higher sample. After the last terminal item, return to one took 690.008 and 657.435 s respectively.

The first interval includes upload, threshold crossing, metric windows, publication and alarm evaluation. A sampled task count is not a precise launch timestamp. Preserve the 60-second cooldown initially. Both first actions already selected the largest step. Obtain timestamps for the first direct observation above 50, metric period, first visible datapoint, alarm reason, policy action, ECS pull/start, first receipt, last completion and return to minimum. Compare bounded pre-warming for predictable bursts against normal reactive operation. Evaluate a faster signal only if measured waiting justifies added cost. Keep SQS visible depth as the scaling requirement.

1. Write a new run directory per UTC run ID and commit. Refuse overwrite. Hash each fixture, ordered manifest, container digest and configuration. Keep synthetic and representative photo sets separate.
2. Use at least three balanced blocks of one, auto and five with rotated starting order, identical 1,000 JPEGs, 25 clients, zero delay and matching task resources. Require baseline depth, DLQ count, health and settled capacity before each trial. Record rejected runs and clock offsets. Obtain individual authorizations before loads or configuration changes.
3. Report nearest-rank per-job P50 and P95 conversion, queue wait and end-to-end latency, success counts, backlog peak, overall and worker throughput, scaling intervals and per-run cost. Show raw run times, median and range. With three trials the run P95 equals the maximum and provides weak tail evidence.
4. Include a second clock for provisioning through final drain. Use task lifetimes, IP time, failed requests, retries, log ingestion, shared monitoring and storage in the full-session model. Divide by successes and multiply by 1,000. Reject incomplete runs from speed comparisons while showing their failures. Do not infer linear scaling.

## Demonstration

Prepare slow operations early within approved windows. Use the [historical benchmark](evidence/phase-7/index.html) and [AWS charts](evidence/phase-6-charts/index.html) as labelled backups. No step here authorizes a live action.

| Step | Student action | Proof or stop condition |
| --- | --- | --- |
| 1 | Sign in and select a landscape photo. | Progress and reservation ID, no credentials on screen. |
| 2 | Show original preview and private S3 object. | Exact key, size and event configuration. |
| 3 | Explain SQS arrival. | Isolated captured event and queue time. Never steal a live receipt for the demo. |
| 4 | Trace worker processing. | Dockerfile, ECR digest, Fargate revision, matching worker and message IDs. |
| 5 | Open DynamoDB metadata. | Key hash, status, dimensions, attempts and latency. |
| 6 | Download and decode the thumbnail. | Aspect ratio, bytes saved and persistent gallery after refresh. |
| 7 | Show 100-image progress and approved LT-10. | All expected IDs, transfer errors and batch totals. |
| 8 | Compare queue growth with task changes. | Visible depth, policy, 1–5–1, benchmark differences and time limits. |
| 9 | Follow a corrupt fixture. | Attempts, redrive, terminal reason and no thumbnail. |
| 10 | Demonstrate controlled task loss. | Old and new task, completed backlog and separate abrupt-crash evidence. |
| 11 | Replay an already completed event. | Unchanged row, attempt count, timestamp and checksum. |
| 12 | Explain dashboard, health and alarms. | Show timed transitions and redacted delivery receipts. |
| 13 | Trace an approved Git change. | Tests, scans, digest, deployment and 150-pixel result. |
| 14 | Show controlled failed verification. | Automatic rollback, restored canary and failed run. |
| 15 | Review Terraform, network, IAM, security and budget. | Plans, redacted apply evidence, lock, restricted trust and no drift. |
| 16 | Export evidence and close the session. | Verify idle first. After evaluation prove separately approved destruction and remaining cost check. |

Use the [33 practice questions](viva-practice.md) and ask an independent examiner to vary failure cases. A successful rehearsal requires the student to predict the result, point to a control and explain its limit. Record corrections before repeating missed questions.

## Approval boundary

Local code, static analysis, mocks and planning can proceed within the agreed phase. For every real change, deployment, large load or potentially billable experiment present the **exact account and region privately**, affected resources and actions, saved plan counts and replacements or an explicit non-Terraform designation, immediate and monthly cost before credits, duration, cleanup procedure and risks. Include exact failure handling and artifact retention. Wait for explicit approval. Re-plan and return for review if scope changes. Prior phase permissions do not carry forward.

Each bootstrap apply, state migration, application apply, load experiment, deployment, shutdown apply and destroy requires its own decision. Verify the user is available to review shutdown before starting supervised capacity. Keep the idle configuration as the default. No plan in this audit requests permission for a future AWS operation.
