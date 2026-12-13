# PixelFlow · Viva practice

[Demo sequence](remediation-plan.md#demonstration) · [Design](architecture-review.md) · [Measurements](benchmark-results.md) · [Threat model](security-review.md)

Start with a blank sheet. For each answer, draw the request path, predict a failure and locate evidence in the repository. Ask a partner to change one assumption. The answers describe Phase 7 unless explicitly labelled as planned. Passing a rehearsal requires explaining the consequences in your own words.

## Architecture and SAA-C03 reasoning

**1. Why put a queue between storage and computation?**  
Storage accepts a burst independently of worker availability. The queue holds small notifications while workers pull work at their own rate. This trades immediate results for buffering and retry. With no workers the queue grows, so age and retention matter even if every upload succeeds.

**2. Where do the bytes travel?**  
Today the test client sends a PUT directly to S3. The event identifies the object. A worker reads the original, generates a JPEG and stores it in a separate bucket. The planned browser will obtain signed URLs from an authenticated API and transfer the bytes directly with S3. The API will handle authorization and metadata.

**3. Why can a thumbnail never retrigger this route?**  
Only the input bucket has an ObjectCreated notification. The worker writes exclusively under thumbnails/ in the separate output bucket. Verify both bucket configurations and the restricted task policy. A future output notification or permission to write inputs would require reassessing recursion.

**4. How available is a two-AZ service with one task?**  
Two subnets give the scheduler alternative placement. One running task can still be interrupted, and replacement takes time. A queue can buffer work during that gap. Two replicas placed across zones would reduce exposure at greater cost. No regional failover has been tested.

**5. Why can a worker in a public subnet be unreachable from the internet?**  
An IP and route enable connectivity. The worker security group has no inbound rules, and the application opens no listener. Long polling initiates an outbound HTTPS connection. Return traffic is allowed for that connection. General outbound 443 remains an exfiltration risk.

**6. Would private subnets alone work?**  
Without a route to service endpoints, a fresh task could fail before processing anything. It needs registry and layer access, logging, SQS, S3, DynamoDB and the regional identity check. Price every endpoint per AZ. Explain why the calculated endpoint run rate exceeds the budget and which gateway endpoints could be evaluated first.

## Distributed systems and data

**7. Why avoid an exactly-once claim?**  
Standard queues can deliver duplicates. A successful commit followed by a failed message deletion can also cause another delivery. The system aims for one logical result. It verifies the existing row and avoids recomputing a completed matching upload.

**8. What does the image ID hash identify?**  
It hashes the exact UTF-8 object key. Two paths with identical pixels are two jobs. Overwriting one key would reuse an ID. Generate immutable unique keys and use ETag preconditions to reject a changed original. The key hash cannot establish content integrity.

**9. How is the output protected after a crash?**  
The first worker conditionally creates the JPEG using If-None-Match and a SHA-256 checksum. On a precondition failure the next worker checks checksum and content type before reuse. A different output is a conflict. This matters during release changes that alter image dimensions.

**10. How do visibility and leases differ?**  
Visibility temporarily hides a received message. The database lease identifies the worker allowed to update the job. A duplicate can arrive under another receipt, so visibility is insufficient for logical ownership. By default a 60-second lease is shorter than 120-second visibility. Both need renewal during long work.

**11. Can an old worker win after pausing?**  
A new claimant obtains a new token after expiration. Renewal and completion require the matching token, PROCESSING state and an unexpired lease. An old process can still attempt an S3 write. Conditional creation and checksum verification limit that separate side effect.

**12. What if the worker dies after the S3 PUT?**  
The receipt eventually becomes visible. A replacement can reclaim the expired row, regenerate the bytes, verify the existing output, commit metadata and acknowledge. Distinguish the Phase 4 abrupt local termination from LT-07, where a supervised ECS stop allowed graceful handling.

**13. When should a job become FAILED?**  
An individual decoding error records an attempt and leaves the message eligible for retry. Only an observed matching DLQ event allows reconciliation of an unfinished, unowned job. The current operator step is a gap for unattended browser status. Three attempts per ten corrupt inputs yielded thirty failures but only ten failed jobs.

**14. Why use a batch index and a separate detail read?**  
A partition key lookup retrieves one image. A batch index groups related jobs without a full table scan and requires pagination. Index updates may lag. Use a consistent base-table read for authoritative status and enforce ownership before returning any item.

**15. Why can the queue say zero while work remains?**  
Received messages may be invisible while workers process them. Approximate metrics may also arrive late. Consider both visible and in-flight messages before scale-in, retain protection during processing and reconcile terminal job counts independently before declaring a batch complete.

## Containers, identity and deployment

**16. Which identity pulls the container and which reads an image?**  
ECS uses the execution role to pull from ECR and write logs. Application code obtains task-role credentials for data operations. Splitting them avoids granting the worker broad deployment access. Inspect both policies and the startup identity check.

**17. How does the queue restrict S3 publishing?**  
The service grant requires the expected account and exact input bucket ARN. This limits confused-deputy exposure. An independent IAM permission could still authorize a direct send. Review publishers and validate the event, source and current object before processing.

**18. What does non-root execution solve?**  
UID 10001, dropped capabilities and a read-only filesystem reduce the effects of compromised image processing code. They cannot prevent misuse of available role credentials or memory exhaustion. Apply decoder limits, patch dependencies and test resource usage with adversarially large decoded images.

**19. Why protect a signed URL like a password?**  
Until expiry it can confer the signed capability on its holder. The proposed API verifies ownership first, signs one operation for one key, limits time and binds required headers. Avoid storing query strings, restrict quotas and test replay. CORS only constrains browser behavior and cannot authenticate a caller.

**20. How will GitHub authenticate without stored AWS keys?**  
A protected job will obtain an OIDC token. AWS will check the issuer, audience and exact subject before granting temporary credentials. An environment subject requires branch restrictions in GitHub as well. PR checks should have no deployment token. This trust is planned.

**21. Why record both tag and digest?**  
A commit tag connects source to release. A digest identifies the artifact pulled. Verify the scanned artifact reaches ECR and the active task runs the same digest. Preserve a previously verified image and ACTIVE revision for rollback. An old image with known findings is a poor recovery candidate.

**22. Can a stable service be broken?**  
Yes. A zero-task service can be stable, and a running process can produce wrong dimensions. Require an active healthy task using the intended digest and a new canary whose output is decoded. The planned negative test deliberately fails verification and checks restoration independently.

**23. Why rolling deployment instead of traffic shifting?**  
Workers pull shared receipts. A load balancer cannot assign a share of SQS messages to a target group. Rolling replacement fits this service if old and new versions share compatible contracts. For stronger isolation, validate a separate queue before production use.

## Terraform and operations

**24. What does Terraform state provide?**  
It maps configuration addresses to real resource identities. Empty state on another laptop can cause attempted recreation. Current state lives outside the checkout. The proposed backend adds versioning, restricted access and locking. Protect state because sensitive values can remain in it.

**25. Is a zero-change plan sufficient proof?**  
It compares configured resources and tracked fields with a refreshed view. Unmanaged resources and ignored fields need independent readback. Today desired count is delegated to scaling. After a CI handoff, compare the live revision with the approved release manifest too.

**26. How can Terraform accidentally undo a deployment?**  
The service currently points to a Terraform-managed revision. An external update can appear as drift. Agree who owns revisions, retain the previous one and require a plan after a CI release. Verify infrastructure changes still reach the service through the approved template.

**27. How would you diagnose a quiet worker?**  
First check whether capacity is intentionally zero. Compare visible depth, in-flight depth and oldest age. Inspect task placement, digest, startup role, poll errors and last progress. A blocked loop and an intentionally idle long poll require different responses. A container liveness check is still pending.

**28. How do you prove an alarm works?**  
Begin with a measured healthy interval, introduce a single controlled condition, record the breaching datapoint, ALARM and notification receipt, then correct it. Record a fresh recovery datapoint and OK. A dashboard screenshot, forced state change or configured subscription alone cannot establish delivery.

## Performance and cost

**29. Why did automatic scaling take 194.41 seconds?**  
In LT-04 about 158.73 seconds elapsed before the alarm and another 23.56 seconds from policy action to a higher running sample. Extra workers arrived near the end. The first interval includes publication and evaluation as well as workload formation. A shorter cooldown would not directly remove that interval.

**30. Does 4.89× speedup on five workers prove linear scaling?**  
No. The observation compares one trial per mode with five tasks already ready in one case. Compare repeated runs with the same dataset digest, release and upload concurrency. Include startup, scale-in and cost. Other bottlenecks may dominate on larger inputs.

**31. Why is P95 conversion so much smaller than P95 completion?**  
Conversion measures only the image transformation. Completion includes waiting and storage work. In LT-03 conversion P95 was 123 ms while end-to-end P95 was about 207.56 seconds. A queue can dominate latency even when each transformation is quick. Percentiles of separate components generally cannot be added.

**32. How would you allocate a $5 monthly budget?**  
At the current rate one continuously running task and IP cost about $13.12 before other services. Use bounded supervised sessions. Track total task lifetimes, IP time, requests, logs and storage. Remove temporary monitoring through approved plans and verify actual capacity. Budget emails are warnings and cannot enforce shutdown.

**33. When is cleanup complete?**  
Idle operation leaves the registry, jobs, queues and other infrastructure. After evaluation archive redacted evidence, obtain each required approval, remove only approved objects and destroy project-owned resources in dependency order. Verify listings, state and later costs. Treat separately protected backend versions and shared identities explicitly.

## Rehearsal record

For each session record date, student, release SHA, question number, prediction, evidence located, follow-up, correction and retest. Suggested follow-ups include a delayed duplicate after a deployment, a successful PUT with a disconnected browser, a healthy deployment with no task, and a missing CloudWatch datapoint. No personal assessment has yet been performed.
