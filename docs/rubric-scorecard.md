# PixelFlow · 70-mark evidence scorecard

**13 December 2026 · Phase 9B · Final acceptance open**

The original 30/70 baseline remains historical. The [hosted CI run](https://github.com/SyedAsad108/PixelFlow/actions/runs/49092600056) at `5b75abe` demonstrates quality gates, Docker build and scanning. [Pull request #1](https://github.com/SyedAsad108/PixelFlow/pull/1) triggered a separate [pull_request run](https://github.com/SyedAsad108/PixelFlow/actions/runs/49096209311) for Phase 9B. This verifies both triggers. Local Phase 9B tests do not establish cloud delivery. This update changes CI/CD evidence only.

**Phase 8C update · 13 December 2026** · [Partial site deployment and local infrastructure](phase-8c.md). Private S3 origin verified. CloudFront is awaiting AWS account verification. C2, C3, C5 and C6 live checks remain open. No additional points assigned.

**Phase 8B update · 13 December 2026** · [Six dashboard views](frontend.md) and [Chrome tests](evidence/phase-8b-local.txt) now support C2, C5, C6, C8 and C9 locally. Retain 30/70 evidence points until complete checkpoint criteria are met. The cloud path, real identity, managed reconciliation, release evidence and individual rehearsal remain open.

**Phase 8A update · 13 December 2026** · [Ten local routes](backend.md) and [48 API tests plus 101 existing checks](evidence/phase-8a-local.txt) support C2, C5, C6 and C8. The 30/70 internal baseline remains unchanged. The combined checkpoints still require browser, deployment, authorization, delivery or handoff evidence.

[Supplied rubric](evaluation-brief.md) · [Gap analysis and tests](rubric-audit.md) · [Prioritized plan](remediation-plan.md) · [Evidence index](../PROGRESS.md)

**Official marks are unassigned.** The supplied rubric gives nine maxima and no point allocation within each criterion. The institution awards whole marks and can assess viva performance individually. The following is a conservative planning measure. Each explicitly listed checkpoint is worth one internal point. A checkpoint requiring several demonstrations stays at zero until all of them pass. No partial points, no credit for future work, no bonus for writing this audit. The rightmost figures are conditional targets if all remaining checks pass, not a forecast of the examiner's decision.

| Criterion | Max | Verified evidence points | Conditional target | Acceptance blocker |
| --- | ---: | ---: | ---: | --- |
| [1 · Architecture](rubric-audit.md#c1) | 8 | 4 | 8 | Browser path, trust diagram, trade-offs and review |
| [2 · AWS implementation](rubric-audit.md#c2) | 12 | 10 | 12 | Browser round trip and unattended failure handling |
| [3 · IaC and automation](rubric-audit.md#c3) | 10 | 5 | 10 | Remote locking, clean AWS recreation and teardown |
| [4 · CI/CD](rubric-audit.md#c4) | 10 | 4 | 10 | Federation, immutable publish, revision retention, live rollout and recovery |
| [5 · Security](rubric-audit.md#c5) | 8 | 4 | 8 | Access controls, IAM review, repeatable scans and threat validation |
| [6 · Monitoring and reliability](rubric-audit.md#c6) | 7 | 4 | 7 | Failure rate, independent alarm cycles, delivery and health |
| [7 · Cost and hygiene](rubric-audit.md#c7) | 3 | 1 | 3 | Calculator estimate and verified final cleanup |
| [8 · Documentation and Git](rubric-audit.md#c8) | 5 | 2 | 5 | Source is published. Full handoff and live deployment history remain open. |
| [9 · Demo and viva](rubric-audit.md#c9) | 7 | 0 | 7 | Individual demonstration and oral assessment unobserved |
| **Total** | **70** | **34** | **70** | **36 internal checkpoints open** |

## How the baseline was counted

Each numbered item below is one checkpoint. Numbers restart within each criterion. Links in the table lead to direct evidence and acceptance tests. Retain this baseline when updating the scorecard.

| Criterion | Supported on entry | To prove before closure |
| --- | --- | --- |
| 1 | 1 requirements, 2 worker data flow, 3 two-zone network design, 4 queue scaling design | 5 full browser-to-download diagram, 6 IAM and network boundaries, 7 recovery and availability decisions, 8 all six pillars with trade-offs |
| 2 | 1 S3 route and isolation, 2 SQS delivery, 3 retry and DLQ, 4 verified ECR digest, 5 Fargate output, 6 DynamoDB consistency, 7 duplicate handling, 8 replacement, 9 scale-out, 10 scale-in | 11 authenticated browser upload and retrieval, 12 unattended terminal status and gallery correctness |
| 3 | 1 managed core, 2 variables and tags, 3 version and dependency controls, 4 format/validate/mock tests, 5 clean drift checks | 6 remote state and lock, 7 environment isolation and reusable structure, 8 full stack including API and CI identity, 9 clean AWS recreation, 10 repeatable teardown |
| 4 | 1 push/PR triggers, 2 quality gates, 3 hosted Docker build, 4 scan | 5 OIDC, 6 immutable publish, 7 retained revision, 8 rolling update, 9 positive verification, 10 negative verification and rollback |
| 5 | 1 private TLS-enforced S3, 2 storage and queue encryption, 3 separate non-admin runtime roles, 4 no ingress and hardened container | 5 IAM negative tests and transport enforcement, 6 user authorization and temporary deploy identity, 7 continuous scan coverage and triage, 8 threat mitigations tested |
| 6 | 1 correlated logs, 2 queue and service metrics, 3 dashboard and latency/throughput queries, 4 replacement and recovery | 5 failure rate and liveness, 6 five independent alarm cycles, 7 notification delivery and response drill |
| 7 | 1 budget and verified idle inventory | 2 saved calculator estimate, unit costs and sizing, 3 verified destruction and residual-cost check |
| 8 | 1 worker/infra setup and tests, 2 benchmark and troubleshooting evidence | 3 complete submission guide, 4 clean versioned history and collaboration controls, 5 independent clone and reproduction |
| 9 | None. Logs support rehearsal. Personal understanding cannot be established from files. | 1 architecture and Terraform, 2 user journey, 3 operations and scaling, 4 fault handling, 5 deployment and rollback, 6 security and cleanup, 7 individual answers and follow-ups |

## Non-negotiable acceptance gates

- **Open** · Checklist item 5 needs an actual Git-triggered deployment. Items 1–4 have historical AWS evidence.
- **Open** · API, authenticated React journey, LT-10, repeat trials and functional rollback.
- **Open** · Remote backend, independent recreation, threat review, alarm delivery, cost export and post-evaluation deletion.
- **Open** · The student can explain the controls, measurements, trade-offs and failure cases during a rehearsal.
- **Standing rule** · A hard-coded AWS key invokes the supplied security cap. A scan with no matches does not remove that rule. A console-only rebuild does not satisfy the Terraform requirement.

For each later review record date, commit, environment, check ID, command, expected and actual result, redacted artifact, reviewer and remaining issue. Keep historical failed checks alongside verified corrections. Re-evaluate evidence after changes to identity, data layout, container or network configuration.
