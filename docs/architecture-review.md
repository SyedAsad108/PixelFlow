# PixelFlow architecture review · 13 December 2026

**Problem.** Let a student upload a burst of photos, close the browser and later retrieve proportional JPEG thumbnails. Preserve one logical job per immutable object, contain corrupt files and scale the consumers within a small budget. A successful upload only confirms storage. The job succeeds when the output is durable and the worker commits the matching metadata.

[Evidence audit](rubric-audit.md) · [Trust and risks](security-review.md) · [Implementation order](remediation-plan.md)

## Current stack and proposed boundaries

Solid connections show existing paths, including conditional resources when enabled. Dashed connections show future work. The two subnets are alternatives for task placement. The drawing does not assert a running task in each. Both currently have zero workers.

```mermaid
flowchart TB
  subgraph Planned["Planned · authenticated web client"]
    U["React · progress, status and gallery"]
    A["API Gateway · token verification"]
    F["Lambda · owner checks, signing and queries"]
    U -.->|authorize, create job and poll| A
    A -.-> F
    F -.->|short-lived URLs and status| U
  end
  subgraph Mumbai["AWS ap-south-1 · managed regional services"]
    S["Private S3 · originals"]
    Q["SQS Standard · jobs"]
    D["DLQ · isolated failures"]
    T["DynamoDB · imageId and batch index"]
    O["Private S3 · thumbnails only"]
    R["ECR · immutable releases"]
    M["CloudWatch · logs and metrics"]
    P["Conditional alarms and scaling policies"]
    E["ECS service · idle 0 or active 1–5"]
    subgraph Network["VPC 10.42.0.0/16 · no worker ingress"]
      B["ap-south-1a · public /24"]
      C["ap-south-1b · public /24"]
      W["Task ENI · public IPv4 · outbound TCP 443"]
      G["Internet gateway · public service endpoints"]
      B --> W
      C --> W
      W --> G
    end
    E -->|placement| B
    E -->|placement| C
    S -->|ObjectCreated| Q
    Q -->|exhausted receives| D
    W -->|long poll, renew, delete| Q
    W -->|read| S
    W -->|claim, renew, commit| T
    W -->|conditional PUT| O
    R -->|execution role pulls image| W
    W -->|structured logs| M
    Q -->|visible and in-flight| M
    M --> P
    P -->|automatic mode| E
  end
  L["Operator · DLQ reconciliation"] -->|inspect| D
  L -->|conditional FAILED| T
  U -.->|signed PUT bytes| S
  U -.->|signed GET bytes| O
  F -.->|owner-bound job and queries| T
  F -.->|operator metrics| M
  H["GitHub Actions · protected OIDC"] -.->|push digest| R
  H -.->|register and update| E
```

Network arrows indicate routing. Service arrows indicate logical calls. A public address enables outbound access through the internet gateway. No port mapping or inbound worker rule is required because consumers initiate long polls. The API signer will grant scoped access to objects while S3 transfers the bytes. The output bucket has no event notification. This separation prevents recursion even though the source rule covers every created object.

## Decisions

| Decision | Why | Consequence and review trigger |
| --- | --- | --- |
| ADR 01 · Retain Standard SQS and pull workers | A buffer accepts bursts and allows recovery independent of the browser. | Duplicate or out-of-order deliveries require immutable keys, token-checked leases, conditional output writes and acknowledgement after durable success. Revisit ordering only if overwrite semantics change. |
| ADR 02 · Retain the small public-subnet demo | Two eligible zones, no NAT, no listening service and zero worker IP cost while idle. | Outbound HTTPS can reach arbitrary destinations. Use a dedicated network, narrow IAM and strict input validation. Revisit private endpoints before processing sensitive or untrusted production data. |
| ADR 03 · Use on-demand job storage | Conditional updates provide ownership, and a batch index avoids scanning all jobs for progress. | The index can lag. Read the base item consistently for authoritative status. Add owner queries before exposing any gallery. |
| ADR 04 · Keep automatic mode opt-in | This deployment can scale within 1–5 when supervised. Idle mode removes workers, alarms and policies. | Uploads can expire in the queue if nobody starts the service. Show actual availability, block new demo admissions while off and drain before shutdown. |
| ADR 05 · Propose remote state and rolling release | Versioned state and locking support reproducibility. ECS already supports rolling replacement and rollback. | Protect the backend separately. Keep one revision owner, retain a known-good digest and use a real application check. See the [release contract](remediation-plan.md#release-contract). |

## Network alternatives

The current ENI uses service public endpoints through a route to the internet gateway. The [Mumbai VPC rates](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonVPC/current/ap-south-1/index.json) give $0.005 per public IPv4-hour and $0.013 per interface endpoint AZ-hour for this comparison. Use 730 hours/month, before credits, data and taxes. These are network-only figures.

| Option | Reachability and remaining risk | Estimated run rate |
| --- | --- | --- |
| Current | No inbound traffic. A compromised task can still reach arbitrary HTTPS endpoints. | $0 idle, $3.65 per continuously assigned task IP per month. |
| Add S3 and DynamoDB [gateway endpoints](https://docs.aws.amazon.com/vpc/latest/privatelink/gateway-endpoints.html) | Add scoped endpoint policies to service routes. Other public services still require outbound connectivity. A blanket VPC-only bucket rule could block browser access. | No gateway endpoint hourly charge. Existing IP cost remains. |
| Two private subnets without NAT | Restrict egress to endpoint security groups and gateway prefix lists. Use private DNS and interface endpoints for [ECR API and Docker registry](https://docs.aws.amazon.com/AmazonECR/latest/userguide/vpc-endpoints.html), Logs, SQS and [regional STS](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_sts_vpc_endpoint_create.html) for the current identity check, plus S3 for layers/objects and DynamoDB gateways. | 5 × 2 × 730 × $0.013 = **$94.90/month**, even idle, plus [PrivateLink processing](https://aws.amazon.com/privatelink/pricing/). Re-evaluate service calls, including task protection, before sizing. |
| Private with NAT | Removes public task addresses while preserving general outbound access. One NAT introduces a shared failure domain. Per-AZ NAT improves independence. | Hourly gateways, public IPs and per-GB processing apply even at small volumes. Obtain a regional estimate before considering it. |

**Recommendation.** Keep the supervised network for this budget. Review free gateway endpoints separately. A private trial must verify cold image pull, regional credentials, protection, logging, real processing and blocked arbitrary egress in each AZ. A gateway endpoint alone cannot replace all internet access. No networking changes were made.

## Failure domains

| Loss | User-visible effect | Detection and recovery |
| --- | --- | --- |
| Browser or signer | Upload can be abandoned or URL expires. An uploaded job can continue. | Refresh from durable state. Renew only for the same authorized key after checking status. Expire abandoned reservations separately from processing failures. |
| S3 or event delivery | PUT or thumbnail read fails, or an upload has no matching claim. | Compare object and job age. Reconcile orphaned uploads under operator control. Never acknowledge a failed PUT as completion. |
| Queue or worker | Work waits or returns after visibility expiry. | Inspect age and in-flight counts. Back off on poll failures. Reclaim only expired leases. Retention limits recovery. |
| One task or one AZ | At one replica, processing can stop temporarily. | ECS can replace the task in an eligible subnet subject to capacity. Measure recovery using events and a successful job. An AZ outage has not been tested. |
| ECR or log bootstrap | New tasks may fail to start. | Inspect stopped reason, endpoint reachability, role grants and digest. Preserve the previous release. |
| DynamoDB | Claims or terminal commits can fail. | Leave unacknowledged and retry. Reuse verified output after a crash. A stale token must never commit. |
| CloudWatch or scaling | Delayed demand response or missing alarms. | Compare direct queue and ECS reads with last sample time. Escalate stale telemetry. Keep task protection during work. |
| Region | All regional processing can be unavailable. | Single-region teaching design. No tested disaster recovery or cross-region replication. Recreate from reviewed infrastructure and recover only from actual retained data. |

## Well-Architected review

The [six AWS pillars](https://docs.aws.amazon.com/wellarchitected/2024-06-27/framework/definitions.html) organize this review. It is an internal assessment.

| Pillar | Control and observation | Evidence still needed |
| --- | --- | --- |
| Operational excellence | [Seven log queries](observability.md) and a clean plan. | Independent alarms, runbook action and automated release history. |
| Security | Private storage, distinct roles and non-root container in [readback](evidence/audit-20261213-aws.txt). | Negative access tests, transport guardrails and OIDC restrictions. |
| Reliability | [500 completions during replacement](evidence/phase-7/LT-07/result.json). | Unattended DLQ handling and stalled-loop replacement. |
| Performance efficiency | [4.27 to 20.87 images/s](benchmark-results.md) across one and five ready tasks. | Repeated runs, realistic larger inputs and timing decomposition. |
| Cost optimization | Zero running tasks at audit, $5 alert budget. | Full-session cost per successful image and Calculator export. |
| Sustainability | Off between demonstrations and bounded maximum workers. | Compare successful images per billed vCPU-second, storage lifetime and idle time. No carbon savings inferred. |
