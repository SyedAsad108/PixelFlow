# PixelFlow threat model and scan review

**13 December 2026 · Development · Local and read-only assessment.** Protect image bytes, job integrity, deploy authority, state, availability and the $5 budget. The browser and uploaded bytes are untrusted. Even a valid notification can be stale or duplicated. The repository and CI will become a separate trust boundary before the first deployment.

[Architecture](architecture-review.md) · [Live configuration](evidence/audit-20261213-aws.txt) · [IAM source](../terraform/iam.tf) · [Acceptance tests](rubric-audit.md#c5)

## Privilege map

| Principal | Current authority | Residual risk and verification |
| --- | --- | --- |
| S3 service | Source queue SendMessage grant conditioned on exact bucket ARN and account. Redrive allow list limits source. | Same-account IAM could also grant direct send. Inventory grants and deny an unrelated publisher in test. Validate object identity before processing. |
| ECS execution | Registry token on * and pull on one repository, stream creation and events on the worker log group. | Verify no job reads or writes. Registry authentication does not imply permission to pull other repositories. |
| ECS task | Receive, renew and delete from main queue, attributes, source GetObject, thumbnail Get/Put, job Get/Put/Update, cluster task protection. | Input includes all keys and protection covers peer tasks. Restrict source to the canonical prefix after testing compatibility. Test unrelated task, bucket, table, queue and IAM denials. Review cluster isolation. |
| Both ECS roles | Trust ecs-tasks.amazonaws.com with source account and regional ECS ARN conditions. One inline policy each. | No explicit IAM permissions boundary is attached. Neither policy grants administrator access. A trusted actor able to register tasks and pass roles is privileged. Audit PassRole separately. |
| Local operator | Uses the existing AWS profile for Terraform and supervised reconciliation. | Effective account-wide rights, other principals and organizational policies were not certified. Split provisioner, read-only reviewer and DLQ observer responsibilities. |
| Proposed API and observer | Sign only generated upload keys and authorized completed thumbnails. Keep operator metrics separate. Observer reads only its own failure queue and updates matching rows conditionally. | Verify users cannot select paths, read others' jobs, view raw errors or change state. No secrets in the frontend. Never expose receipt handles. |
| Proposed CI | Short sessions via [GitHub OIDC](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws). | Exact issuer, audience sts.amazonaws.com and one repo/environment subject. Protect deployment branch via environment rules. Restrict deployment to one service and PassRole to both named ECS roles with iam:PassedToService. Deny Terraform state access. |

## Threat register

Priorities reflect potential impact in a classroom deployment. Each test is pending unless linked to observed evidence.

| Priority and scenario | Existing safeguard | Residual exposure, next control and test |
| --- | --- | --- |
| P0 · Signing abuse or leaked URL | No signer deployed. Private buckets and HTTPS policies exist. | Authenticate first, enforce owner, per-user quotas, server-generated keys, signed size/checksum and conditional PUT. Reject changed body, reused key, expired signature, anonymous and cross-user access. A bearer URL can be shared until expiry. Strip query strings from logs and evidence. |
| P0 · Credentials or state disclosed | Local backend outside OneDrive. [Snapshot scan](evidence/audit-20261213-secrets.txt) returned zero matches. | No historical commits were available. Inspect ignored-file rules, redacted logs and all Git history before publishing. Keep raw plans, state and backups private. Use short-lived roles. For unavoidable application secrets use scoped SSM SecureString or Secrets Manager, never an embedded key. |
| P0 · Compromised release or untrusted PR | Immutable ECR tags and pinned digest. | Restrict deploy subject, pin third-party actions, prohibit privileged PR execution, verify digest and bind approval to SHA. Prove fork and failed checks cannot release. Block known vulnerable historic digests. |
| P1 · Malformed file, decompression bomb or forged MIME | [Decoder](../worker/image_processor.py), 25 MiB and 16 million pixels, constrained container. | Content sniffing and decoder errors must override claimed type. Reject truncated, animated where unsupported, oversized and high-pixel fixtures without output or sensitive logs. Measure worst-case memory and test bounded retries. |
| P1 · Forged, delayed or duplicate event | Key hash, conditional registration, ETag checks, tokenized claims and [three observed replays](evidence/phase-7/LT-01/duplicate-events.json). | Limit publishing roles. Race concurrent receipts, stale ETag and a late owner after lease expiry. Require one matching output, no status regression and no unsafe acknowledgement. |
| P1 · Worker compromise or data exfiltration | UID 10001, read-only root, capabilities dropped, no inbound rule and TLS clients. | TCP 443 permits general egress. Review scoped endpoint policies. Enforce non-TLS denial on both queues while preserving service calls. Test via policy evaluation and positive service integration. Missing explicit denial does not imply plaintext was observed. |
| P1 · Lost failures or operator privacy | Source redrive and operator reconciliation. | Use a durable conditional failure record before any approved DLQ disposition. Test observer crash, repeated delivery and unknown keys. Hide raw error payloads. Ensure historical messages are never silently consumed. |
| P2 · Residual storage, noisy logs or runaway costs | Bounded scaling, three-day default logs, opt-in monitoring and budget thresholds. | Validate tag coverage, stale uploads, log redaction and idle readback. Protect demo admission with a request ceiling. Budget alerts do not cancel work. |

## Static analysis

- [Gitleaks](evidence/audit-20261213-secrets.txt) scanned a temporary non-ignored candidate tree. It cannot assess absent Git history, ignored secrets or future Actions logs.
- [pip-audit](evidence/audit-20261213-dependencies.txt) reported no known issues in direct worker pins. Resolve and scan transitive, test, OS and later npm dependencies. Lock inputs with hashes and record tool and advisory versions.
- [Initial Phase 5 ECR scan](evidence/phase-5-initial-scan.txt) reported 19 HIGH findings. The old tag remains stored. Do not use it as a rollback image. The [Phase 7 scan](evidence/phase-7-scan.txt) completed with empty severity counts for the configured digest. Verify fresh scans before every release and rollback candidate. A successful scan cannot establish complete security.
- [Tool setup attempt](evidence/audit-20261213-iac.txt) and [CLI retry](evidence/audit-20261213-checkov.txt) exited 2. The [completed Checkov run](evidence/audit-20261213-iac-final.txt) exited 1 with policy findings. The command was `checkov -d terraform --framework terraform --skip-download --compact --quiet --output cli`. Source analysis can misinterpret computed settings. No finding was suppressed.

### All 20 failed checks

| Checkov IDs | Count | Disposition for review |
| --- | ---: | --- |
| CKV_AWS_27 | 2 | Both queues report SqsManagedSseEnabled true. Preserve readback and enforce it in Terraform validation. The variable currently permits false. |
| CKV2_AWS_62 | 1 | Source has one queue rule. Output intentionally has none. Test input-only notifications. Adding output events would undermine isolation. |
| CKV_AWS_158, 119, 136, 145 | 5 | Customer-managed key recommendations for two log groups, table, registry and buckets. Distinguish service encryption from customer key control. [DynamoDB defaults](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/EncryptionAtRest.html) protect stored data. Document key rotation, recovery needs and cost before changing keys. |
| CKV_AWS_338, 65 | 3 | Two short log retention settings and idle Container Insights. Intentionally cost-sensitive. Export redacted evidence, verify supervised settings and revisit retention for real user data. |
| CKV_AWS_333, 394 | 2 | Public IP trade-off documented. Pin the selected zone identities for each environment before a provider list change can cause replacements. |
| CKV2_AWS_11, 12 | 2 | Evaluate short-lived VPC flow logs and inspect/restrict the default security group after checking dependencies. The deployed worker uses a separate no-ingress group. |
| CKV_AWS_28, 144, 21 | 3 | No DynamoDB point-in-time recovery, cross-region bucket replication or versioning in the application template. Define acceptable data loss. Evaluate real-data backup and restore separately from reproducible synthetic images. Require versioning for remote state. |
| CKV2_AWS_61, CKV_AWS_18 | 2 | Missing lifecycle rules and bucket access logging. Define expiry by test prefix and protection for evidence. Evaluate a separate restricted audit destination to avoid event recursion. |

Require an owner, rationale, compensating test and review date for any accepted exception. This table is triage, with no permanent exceptions granted.
