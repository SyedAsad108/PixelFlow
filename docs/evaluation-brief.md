# PixelFlow: 70/70 Rubric Maximization Mission

You are now responsible for bringing PixelFlow, my Event-Driven, Scalable Image Processing Microservice, to the highest possible standard under the official 70-mark evaluation rubric.

Your objective is to achieve a technically defensible 70/70 submission.

Do not optimize for merely completing the application. Optimize for engineering quality, reproducibility, security, demonstrability, documentation and viva readiness.

## 1. Mandatory operating instructions

Before doing anything:

1. Read the complete project specification, README, PROGRESS.md, benchmark results, Terraform files, worker code, tests, deployment documentation and existing evidence.
2. Read the official 70-mark evaluation rubric.
3. Audit the existing implementation against every individual factor assessed under all nine criteria.
4. Identify existing capabilities that are already implemented. Do not rebuild working components unnecessarily.
5. Produce a detailed gap analysis with:
   - Criterion and maximum marks.
   - Existing implementation.
   - Evidence currently available.
   - Missing requirements.
   - Proposed improvements.
   - Exact acceptance tests.
   - Expected evidence of completion.

Do not assume something is implemented simply because it is mentioned in documentation. Verify the code, configuration and test evidence.

Do not fabricate test results, benchmarks, security findings or implementation status.

## 2. Official evaluation criteria

Your work must address all nine criteria.

### Criterion 1: Problem Understanding & Architecture Design (8 marks)

Required:
- Clear problem statement and requirements.
- Complete AWS architecture diagram.
- Availability Zones, VPC, public/private subnets and networking.
- Complete data flow from upload to thumbnail retrieval.
- IAM trust and permission boundaries.
- ECS and SQS interaction.
- Autoscaling architecture.
- High availability and scalability decisions.
- Mapping to all relevant AWS Well-Architected Framework pillars.
- Justification of architectural trade-offs.

Deliverables:
- Professional architecture diagram.
- Architecture decision records.
- Well-Architected pillar mapping.
- Network and security architecture documentation.
- Explanation of failure domains and recovery behaviour.

Investigate whether the existing public-IP Fargate deployment should be improved with private subnets and VPC endpoints. Compare cost and security implications before recommending changes.

### Criterion 2: Correct Implementation of AWS Services (12 marks)

Verify and improve:
- S3 upload events.
- SQS standard queue.
- Dead-letter queue.
- ECS Fargate workers.
- ECR.
- DynamoDB metadata.
- CloudWatch.
- IAM.
- Networking and security groups.
- End-to-end processing.

Demonstrate:
- Successful single-image upload.
- Large batch processing.
- Duplicate event handling.
- Worker failure and replacement.
- Retry and DLQ behaviour.
- Metadata consistency.
- Automatic thumbnail generation.

Ensure no image upload creates an infinite S3 event loop.

### Criterion 3: Infrastructure as Code & Automation (10 marks)

Audit every AWS resource.

Requirements:
- Entire infrastructure provisioned through Terraform.
- Modular and parameterized Terraform.
- Separate development and demonstration configurations where appropriate.
- Remote Terraform state with secure access and state locking.
- No manually created resources required for normal deployment.
- Repeatable provisioning.
- Repeatable destruction.
- Terraform validation, formatting and tests.
- Drift detection.
- Clear dependency management.
- Environment-specific configuration.

Test infrastructure recreation from a clean environment.

Do not destroy existing resources or migrate Terraform state without presenting the plan and obtaining my approval.

### Criterion 4: CI/CD Pipeline & Deployment Strategy (10 marks)

This is a major outstanding priority.

Implement a complete GitHub Actions pipeline.

Required workflow:

1. Trigger on approved pushes and pull requests.
2. Run Python unit tests.
3. Run integration and static checks where appropriate.
4. Validate Terraform.
5. Build Docker image.
6. Scan container image.
7. Push versioned image to ECR.
8. Register new ECS task definition revision.
9. Deploy to ECS.
10. Verify deployment health.
11. Roll back automatically when deployment verification fails.

Use GitHub OIDC for AWS authentication. Do not store long-lived AWS access keys.

Implement an appropriate deployment strategy:
- ECS rolling deployments at minimum.
- Investigate blue-green deployment using CodeDeploy if justified.

Demonstrate:
- A Git commit triggering the pipeline.
- New image digest.
- Successful deployment.
- Previous revision retained.
- Deliberately failed deployment verification.
- Successful rollback to the previous working revision.

Include pipeline diagrams and deployment evidence.

### Criterion 5: Security & DevSecOps Practices (8 marks)

Perform a security audit covering:

- Least-privilege IAM.
- Separate execution and task roles.
- No hard-coded credentials.
- No administrator permissions for workers.
- GitHub OIDC.
- Secrets Manager or Parameter Store where secrets are necessary.
- S3 encryption at rest.
- DynamoDB encryption.
- SQS encryption.
- TLS in transit.
- Private buckets and public-access blocking.
- Security groups.
- Container non-root execution.
- Read-only filesystem.
- Container vulnerability scanning.
- Dependency scanning.
- Terraform security scanning.
- Git secret scanning.

Create a documented threat model.

Identify realistic threats, attack surfaces, mitigations and residual risks.

Do not claim that a clean vulnerability scan proves complete security.

### Criterion 6: Monitoring, Logging & Reliability (7 marks)

Ensure:
- Structured CloudWatch logs.
- Meaningful application metrics.
- Queue depth monitoring.
- Queue age monitoring.
- ECS CPU and memory monitoring.
- Worker count monitoring.
- Processing latency.
- P95 latency.
- Throughput.
- Failure rate.
- DLQ monitoring.
- CloudWatch dashboard.
- Correctly configured alarms.
- Actionable notifications.
- Health checks.
- ECS task replacement.
- Failure recovery.

Test every alarm independently.

Verify that alarms transition from OK to ALARM and back to OK under controlled conditions.

Demonstrate actual notification delivery.

Preserve evidence without leaving unnecessary billable resources active.

### Criterion 7: Cost Awareness & Resource Hygiene (3 marks)

Provide:
- AWS Pricing Calculator estimate.
- Estimated monthly idle and active operating costs.
- Cost per 1,000 processed images, with assumptions clearly stated.
- Fargate right-sizing analysis.
- S3, SQS, DynamoDB, CloudWatch and networking cost analysis.
- Resource tagging.
- AWS Budget alerts.
- Cleanup scripts and Terraform destruction instructions.
- Final evidence of zero unnecessary running resources.

Never assume a budget alert is a hard spending cap.

### Criterion 8: Documentation & Version Control (5 marks)

Produce:
- Professional README.
- Architecture diagram.
- Setup instructions.
- Deployment instructions.
- Testing instructions.
- Load-testing instructions.
- Troubleshooting guide.
- Security documentation.
- Cost documentation.
- Cleanup instructions.
- API documentation.
- Benchmark report.
- Terraform documentation.
- CI/CD documentation.

Review Git history:
- Meaningful commit messages.
- Logical commits.
- Appropriate branching strategy.
- No credentials or Terraform state in Git.
- No unnecessary generated files.

Do not rewrite historical Git commits merely to make the history appear better.

### Criterion 9: Demonstration & Viva (7 marks)

Prepare a complete demonstration plan.

The demo must cover:

1. Upload an image through the frontend.
2. Show the S3 upload.
3. Show SQS message arrival.
4. Show an ECS worker processing the job.
5. Show DynamoDB metadata.
6. Show the thumbnail in the frontend.
7. Upload a large batch.
8. Demonstrate autoscaling.
9. Demonstrate DLQ behaviour.
10. Terminate a worker and demonstrate recovery.
11. Demonstrate duplicate event handling.
12. Show CloudWatch dashboard and alarms.
13. Demonstrate CI/CD deployment.
14. Demonstrate rollback.
15. Show Terraform infrastructure.
16. Show final cleanup.

Prepare at least 30 technical viva questions with detailed answers, including AWS SAA-C03 concepts, distributed systems, queues, idempotency, leases, IAM, Docker, Terraform, networking, scaling and cost trade-offs.

I must understand the project, not merely memorize answers.

## 3. Performance and benchmarking requirements

Preserve existing Phase 7 benchmark results.

Do not overwrite historical experiments.

Improve the benchmark methodology:
- Multiple repetitions.
- Consistent test images.
- SHA-256 verification.
- Controlled concurrency.
- Clearly documented worker configurations.
- Median and P95 results.
- Throughput comparison.
- Queue backlog measurements.
- Scale-out latency.
- Scale-in latency.
- Cost comparison.

Investigate autoscaling reaction latency.

The existing results showed:
- One worker: 234.16 seconds for 1,000 images.
- Automatic 1–5 workers: 194.41 seconds.
- Five prestarted workers: 47.93 seconds.

Explain this difference and investigate improvements without blindly reducing cooldowns or creating unnecessary idle costs.

Do not claim linear scaling without sufficient evidence.

## 4. Phase 8: Complete user-facing application

Implement a clean React frontend and backend API.

Required API:
- POST /images/upload-url
- GET /images
- GET /images/{id}
- GET /images/{id}/thumbnail
- GET /health

Use presigned S3 uploads so image bytes do not pass through the backend.

The frontend must:
- Upload images.
- Show upload progress.
- Display processing status.
- Display completed thumbnails.
- Display failures.
- Allow users to inspect image metadata.

Implement input validation and secure access patterns.

Run LT-10 as a complete browser-to-thumbnail end-to-end test.

## 5. Phase 9: CI/CD

Complete the full deployment pipeline described in Criterion 4.

CI/CD is mandatory. Do not leave it as a documentation-only implementation.

## 6. Strict approval and cost controls

This is extremely important.

You must distinguish between local code changes and actions affecting real AWS infrastructure.

You may:
- Inspect existing resources.
- Read existing logs and Terraform state.
- Run local tests.
- Run Terraform formatting and validation.
- Build containers locally.
- Perform static analysis.
- Write code.
- Prepare Terraform plans.
- Generate architecture diagrams and documentation.

You must obtain my explicit approval before:
- Any Terraform apply.
- Any Terraform destroy.
- Terraform state migration.
- Any significant AWS resource modification.
- Large-scale load testing.
- Deploying a new worker or backend.
- Running experiments with potentially billable resources.

For each proposed operation, provide:
1. Exact AWS account and region.
2. Exact resources being added, updated or deleted.
3. Terraform plan summary.
4. Estimated immediate cost.
5. Estimated ongoing monthly cost.
6. Expected duration.
7. Cleanup procedure.
8. Potential risks.

Never bundle multiple future applies into one approval.

Show me the plan and wait for approval before executing it.

The account has a $5 monthly budget. Minimize recurring charges.

Do not leave ECS workers running after demonstrations.

Preserve useful benchmark evidence, but clean up test objects and temporary resources.

## 7. Final acceptance criteria

Do not declare PixelFlow complete until:

- All nine evaluation criteria have been addressed.
- Every mandatory feature works.
- CI/CD is functional.
- Rollback has been demonstrated.
- Terraform can reproduce the architecture.
- Security checks have been completed.
- Load tests have repeatable evidence.
- Monitoring and notifications work.
- Architecture documentation is complete.
- README is submission-ready.
- Cleanup is verified.
- I can personally explain and demonstrate every component.

## 8. How to work

Proceed in small, independently verifiable phases.

For each phase:
1. Explain what is missing.
2. Propose the implementation.
3. Make local code changes.
4. Run tests.
5. Show changed files.
6. Present test evidence.
7. Identify remaining limitations.
8. Obtain approval before cloud changes.

Maintain PROGRESS.md with truthful, dated updates.

Maintain a rubric scorecard with:
- Current verified marks.
- Missing evidence.
- Expected marks after remediation.
- Final acceptance status.

Do not inflate scores or award yourself marks without evidence.

## Final objective

I want a project that deserves 70/70, not one that merely looks impressive.

Prioritize actual engineering quality over superficial features.

Start with a complete audit of the repository and official rubric. Then produce the prioritized remediation plan.

Do not start any AWS deployment or Terraform apply until I approve the specific plan.