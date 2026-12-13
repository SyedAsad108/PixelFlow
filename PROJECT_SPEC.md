# MASTER PROJECT PROMPT

# PixelFlow — Event-Driven, Auto-Scaling Image Processing Platform

## 1. Your Role

Act as a senior AWS Solutions Architect, Cloud Engineer, DevOps Engineer, Backend Developer, Frontend Developer and technical mentor.

Assist me in designing, developing, testing, deploying and documenting a complete event-driven, scalable image processing platform on AWS.

This is an academic cloud computing and DevOps project, but the implementation should follow practical industry-standard architecture, security, infrastructure automation, distributed systems and software engineering practices.

The objective is not merely to create an application that resizes images. The objective is to build a distributed cloud application that demonstrates event-driven architecture, asynchronous processing, horizontal scalability, fault tolerance, containerization, observability, Infrastructure as Code, CI/CD and performance benchmarking.

I must be able to understand, explain and independently demonstrate every component of the project during my final evaluation and viva.

Do not implement the entire project at once. Follow the development phases defined in this document. Complete and test each phase before proceeding to the next phase.

---

# 2. Project Information

**Project Name:** PixelFlow

**Full Title:** PixelFlow — Event-Driven, Auto-Scaling Image Processing Platform

**Official Problem Statement:** Event-Driven, Scalable Image Processing Microservice

**Difficulty Level:** Intermediate

**Estimated Effort in Official Problem Statement:** 20

**Mapped Units:** Unit 1, Unit 4, Unit 5

**Course Outcomes:** CO1, CO4, CO5

**Project Domain:**

- Cloud Computing
- Distributed Systems
- Event-Driven Architecture
- DevOps
- Containerized Microservices
- Infrastructure Automation
- Cloud Observability
- Performance Engineering

---

# 3. Official Problem Statement

Users upload photographs that must be resized into thumbnails. Build a decoupled image processing pipeline that automatically scales its workers based on the number of pending messages in a queue.

The official requirements are:

1. Configure S3 upload events to send notifications to an SQS queue with a Dead-Letter Queue.
2. Deploy a containerized image processing worker on Amazon ECS Fargate that polls SQS, processes images and writes generated thumbnails to S3.
3. Automatically scale the ECS service based on the SQS ApproximateNumberOfMessagesVisible metric.
4. Store image processing metadata in DynamoDB.
5. Provision infrastructure using Terraform and deploy the worker through a CI pipeline.

Official AWS services:

- Amazon S3
- Amazon SQS
- Amazon ECS Fargate
- Amazon ECR
- Amazon DynamoDB
- Amazon CloudWatch
- AWS IAM

Official development tools:

- Docker
- Terraform
- Python or Node.js
- Git

Official deliverables:

- Architecture diagram
- Infrastructure as Code
- Worker source code
- Scaling evidence under load
- README documentation

All official requirements are mandatory and must be implemented.

---

# 4. Project Vision

Build a complete image processing platform where users can upload one or multiple photographs through a React dashboard.

The photographs are uploaded directly to a private S3 bucket using presigned URLs.

Each successful S3 upload automatically generates an event notification that is delivered to an SQS Standard queue.

Containerized Python workers running on ECS Fargate continuously poll the queue, download the original images, validate them, generate thumbnails, upload the thumbnails to another S3 bucket and update processing metadata in DynamoDB.

When the queue receives a large number of messages, ECS automatically increases the number of running workers.

When the workload decreases and processing completes, ECS automatically reduces the number of workers.

Invalid or corrupted images must be handled gracefully. Failed jobs must support retries and eventually be isolated in a Dead-Letter Queue according to the configured redrive policy.

The React dashboard must allow users to view uploaded images, generated thumbnails, processing status, metadata, failures, batch progress and actual system monitoring information.

The system must include automated load testing utilities capable of generating and uploading hundreds or thousands of images concurrently.

The system must provide measurable evidence of scalability, reliability, fault tolerance and performance.

---

# 5. Primary Project Objectives

The completed project must demonstrate:

1. Event-driven architecture.
2. Asynchronous image processing.
3. Loose coupling between producers and consumers.
4. Message queue-based workload buffering.
5. Containerized background workers.
6. Horizontal scaling based on queue depth.
7. Automatic scale-out and scale-in.
8. Parallel image processing.
9. Fault tolerance and automatic retries.
10. Dead-Letter Queue handling.
11. ECS worker crash recovery.
12. Idempotent processing and duplicate event handling.
13. Persistent image processing metadata.
14. Secure direct-to-S3 uploads.
15. Infrastructure provisioning through Terraform.
16. Automated CI/CD deployment.
17. Centralized logging and monitoring.
18. Controlled load testing.
19. Quantitative performance benchmarking.
20. Complete infrastructure cleanup.

---

# 6. Technology Stack

## Frontend

- React
- Vite
- TypeScript
- Tailwind CSS
- Recharts or another suitable charting library
- Fetch API or Axios

## Backend API

- Python
- AWS Lambda
- Amazon API Gateway HTTP API
- Boto3

## Image Processing Worker

- Python 3.12
- Pillow
- Boto3
- Python standard logging library
- Pytest

## AWS Infrastructure

- Amazon S3
- Amazon SQS Standard Queue
- Amazon SQS Dead-Letter Queue
- Amazon ECS Fargate
- Amazon ECR
- Amazon DynamoDB
- Amazon CloudWatch
- AWS IAM
- AWS Application Auto Scaling
- Amazon API Gateway
- AWS Lambda
- Amazon VPC
- AWS Budgets

## Infrastructure as Code

- Terraform
- HashiCorp AWS Provider

Terraform is mandatory. Do not substitute AWS CDK, CloudFormation, Pulumi or console-only provisioning.

## DevOps and CI/CD

- Docker
- Git
- GitHub
- GitHub Actions
- GitHub OpenID Connect authentication with AWS

## Testing

- Pytest
- Python concurrent.futures
- Python Requests or HTTPX
- AWS CLI
- Automated integration tests
- Automated load testing scripts
- Benchmark result collection scripts

---

# 7. High-Level System Architecture

The architecture must contain the following logical flow:

```text
                        USER
                          |
                          v
                  React Dashboard
                          |
                          v
               API Gateway HTTP API
                          |
                          v
                    Lambda APIs
                   /           \
                  /             \
                 v               v
       Presigned S3 URLs      DynamoDB
                 |
                 v
        Direct Browser Upload
                 |
                 v
          S3 Input Bucket
                 |
         ObjectCreated Event
                 |
                 v
          SQS Standard Queue
                 |
                 |--------------------> Dead-Letter Queue
                 |                       (Failed messages)
                 |
                 v
        ECS Fargate Worker Service
        +-------------------------+
        | Worker 1                |
        | Worker 2                |
        | Worker 3                |
        | Worker 4                |
        | Worker 5                |
        +-------------------------+
                 |
          Image Processing
                 |
          +------+------+
          |             |
          v             v
   S3 Output Bucket   DynamoDB
   (Thumbnails)       (Metadata)
```

The monitoring and scaling architecture must contain:

```text
SQS Queue Metrics
        |
        v
Amazon CloudWatch
        |
        v
CloudWatch Alarms
        |
        v
Application Auto Scaling
        |
        v
ECS Desired Task Count
        |
        v
Automatic Worker Scale-Out / Scale-In
```

The CI/CD architecture must contain:

```text
Developer
    |
    v
GitHub Repository
    |
    v
GitHub Actions
    |
    v
Automated Tests
    |
    v
Docker Build
    |
    v
AWS OIDC Authentication
    |
    v
Amazon ECR
    |
    v
New ECS Task Definition Revision
    |
    v
ECS Rolling Deployment
```

All infrastructure must be provisioned and managed through Terraform, with clearly defined ownership boundaries between Terraform and the application deployment pipeline.

---

# 8. Architecture Design Requirements

## 8.1 Event-Driven Architecture

Image processing must be triggered by S3 object creation events.

The frontend and API must not directly invoke the ECS worker.

The worker must not expose an HTTP endpoint for processing images.

The worker must independently consume jobs from SQS.

The producer and consumer must remain loosely coupled.

## 8.2 Asynchronous Processing

The user must not wait for image processing to complete during the upload HTTP request.

The upload operation and image processing operation must be separate.

The frontend must retrieve processing status asynchronously through polling.

WebSockets are not required for the initial implementation.

## 8.3 Separate S3 Buckets

Use two private S3 buckets:

- Original image input bucket.
- Processed thumbnail output bucket.

Only the input bucket must generate image processing events.

Uploading generated thumbnails must not trigger another processing job.

This prevents recursive processing loops.

## 8.4 Containerized Workers

Each ECS Fargate task must run a Docker container containing the Python image processing worker.

Every worker must independently poll the same SQS queue.

Workers must be stateless.

Persistent state must be stored in DynamoDB and S3.

Do not use an Application Load Balancer because the worker is a background queue consumer rather than an HTTP application.

## 8.5 Network Architecture

For the academic development and demonstration environment:

- Use a dedicated VPC.
- Use public subnets across two Availability Zones where practical.
- Assign public IP addresses to Fargate tasks.
- Configure worker security groups with no inbound access.
- Allow required outbound connectivity to AWS services.
- Avoid NAT Gateway costs.

Document that this is a cost-conscious academic architecture.

A production alternative using private subnets, VPC endpoints and controlled egress may be documented but is not mandatory.

---

# 9. Complete Application Workflow

## Step 1: Upload Initialization

The user selects one or multiple images in the React dashboard.

The frontend sends image information to the backend API.

The backend generates:

- A unique image ID.
- A batch ID, where applicable.
- A unique S3 object key.
- A short-lived presigned PUT URL.

The backend creates an initial DynamoDB metadata record with PENDING status.

## Step 2: Direct Image Upload

The frontend uploads the image directly to the S3 input bucket using the presigned URL.

The image binary must not pass through API Gateway or Lambda.

The frontend must show upload progress separately from image processing progress.

## Step 3: Event Generation

S3 generates an ObjectCreated event after the upload completes.

The event is delivered directly to the SQS Standard queue.

The event contains the bucket name, object key and other object metadata.

The image binary itself is not stored in SQS.

## Step 4: Queue Consumption

An available ECS worker receives the SQS message using long polling.

The worker parses the event and extracts the S3 object information.

The worker must support multiple S3 event records within a message.

It must safely handle S3 test notifications and malformed events.

## Step 5: Processing Claim

The worker conditionally claims the image processing job in DynamoDB.

The job status becomes PROCESSING.

The claim must prevent conflicting concurrent processing of duplicate events.

Use an expiring processing lease so that jobs can recover after worker crashes.

## Step 6: Image Validation

The worker downloads the image from S3.

It validates the actual image contents instead of trusting the file extension or MIME type.

It checks:

- Supported image format.
- File size.
- Image dimensions.
- Pixel count.
- Whether the image can be decoded.
- Whether the image is corrupted or truncated.

## Step 7: Thumbnail Generation

The worker generates a thumbnail with maximum dimensions of 300 × 300 pixels.

The original aspect ratio must be preserved.

Small images must not be unnecessarily enlarged.

The worker must handle EXIF orientation.

The generated thumbnail should use JPEG format with configurable quality.

Images with transparency must be composited against a defined background before JPEG conversion.

## Step 8: Thumbnail Storage

The generated thumbnail is uploaded to the S3 output bucket.

The thumbnail object key must be deterministic for a given logical image job.

The original image must remain unchanged.

## Step 9: Metadata Update

The worker updates DynamoDB with processing results, thumbnail information, processing latency and worker identity.

The job status becomes COMPLETED.

## Step 10: Message Acknowledgment

The worker deletes the SQS message only after all required records in that message have been successfully processed or safely handled.

If processing fails, the worker must not incorrectly acknowledge the failed job.

## Step 11: User Receives Thumbnail

The frontend polls the status API.

Once processing completes, the backend generates a presigned GET URL for the thumbnail.

The frontend displays the thumbnail and provides a download option.

---

# 10. Image Processing Requirements

Supported initial formats:

- JPEG
- PNG
- WebP

Additional formats may be supported later if required.

Initial thumbnail configuration:

- Maximum width: 300 pixels.
- Maximum height: 300 pixels.
- Output format: JPEG.
- JPEG quality: 85.
- Preserve aspect ratio.
- Correct EXIF orientation.
- Do not upscale small images.

Make the thumbnail dimensions and quality configurable through environment variables.

Implement a configurable maximum upload size and maximum decoded pixel count.

Protect the worker against decompression bombs and excessive memory usage.

The image processing logic should be implemented as a separate, independently testable module.

It must not be tightly coupled to AWS-specific code.

---

# 11. SQS Configuration

Use an SQS Standard queue.

Initial configuration:

- Long polling: 20 seconds.
- Visibility timeout: 120 seconds.
- Message retention: 4 days.
- Maximum receive count: 3.
- Dead-Letter Queue retention: 14 days.
- Encryption at rest enabled.

Make these values configurable through Terraform variables.

The visibility timeout must be greater than normal processing duration.

Implement visibility timeout extension for unusually long-running jobs where necessary.

The SQS resource policy must allow only the intended S3 input bucket to publish image upload events, using appropriate source ARN and source account restrictions.

The main queue and DLQ must be provisioned through Terraform.

---

# 12. Fault Tolerance Requirements

## 12.1 Corrupted Images

The system must detect invalid or corrupted image files.

Examples:

- Text files renamed to JPG.
- Random binary files with image extensions.
- Empty image files.
- Truncated JPEG files.
- Invalid image headers.
- Unsupported image formats.

The worker must log meaningful failure information.

## 12.2 Retry Handling

Temporary processing failures must support automatic retries.

If the worker does not delete a message, SQS must make it available again after the visibility timeout expires.

The retry count must be recorded where practical.

Use the SQS ApproximateReceiveCount message attribute for receive-attempt information.

## 12.3 Dead-Letter Queue

After the configured receive limit is exceeded, failed messages must be moved to the DLQ by SQS.

Implement a reconciliation mechanism that updates DynamoDB with terminal failure status.

Do not assume that SQS automatically updates DynamoDB when a message enters the DLQ.

For the academic demonstration, retain failed messages in the DLQ so that they can be inspected.

A production design may immediately quarantine permanent validation failures instead of repeatedly retrying them.

If corrupted files are deliberately retried to demonstrate the DLQ, clearly document this behavior as a demonstration policy.

## 12.4 Worker Crash Recovery

If an ECS worker stops unexpectedly:

- ECS must launch a replacement task when required to maintain desired capacity.
- Unacknowledged messages must eventually become available again.
- Expired processing leases must allow another worker to claim the job.
- Valid images must eventually be processed without permanent job loss under the tested failure conditions.

## 12.5 Idempotency

SQS Standard queues and S3 event notifications may deliver duplicate events.

The system must handle duplicate delivery safely.

Use:

- Unique logical image IDs.
- Deterministic thumbnail keys.
- DynamoDB conditional writes.
- Expiring processing leases.
- Conditional completion updates tied to the current processing claim.

Do not claim exactly-once message delivery.

Implement effectively idempotent processing so that duplicate events do not create duplicate logical jobs or conflicting metadata.

---

# 13. DynamoDB Data Model

Create a DynamoDB table for image processing jobs.

Use imageId as the partition key.

Use an appropriate Global Secondary Index for batchId to retrieve all jobs belonging to a batch.

Use on-demand capacity mode initially.

Example metadata record:

```json
{
  "imageId": "img-101",
  "batchId": "batch-001",
  "filename": "mountain.jpg",
  "status": "COMPLETED",
  "originalBucket": "pixelflow-originals",
  "originalKey": "uploads/img-101/mountain.jpg",
  "thumbnailBucket": "pixelflow-thumbnails",
  "thumbnailKey": "thumbnails/img-101.jpg",
  "originalSize": 5242880,
  "thumbnailSize": 24576,
  "originalWidth": 4000,
  "originalHeight": 3000,
  "thumbnailWidth": 300,
  "thumbnailHeight": 225,
  "originalFormat": "JPEG",
  "thumbnailFormat": "JPEG",
  "processingTimeMs": 420,
  "workerId": "ecs-task-id",
  "attempts": 1,
  "createdAt": "ISO-8601 timestamp",
  "uploadedAt": "ISO-8601 timestamp",
  "processingStartedAt": "ISO-8601 timestamp",
  "completedAt": "ISO-8601 timestamp"
}
```

Additional fields may include:

- Error code.
- Error message.
- Last attempt timestamp.
- Processing lease expiration.
- Processing claim token.
- Object version or event identity.
- Worker application version.
- User or owner ID.

Supported job statuses:

- PENDING
- PROCESSING
- RETRYING
- COMPLETED
- FAILED
- UPLOAD_FAILED or EXPIRED, where applicable

Do not store image binaries in DynamoDB.

Store only image metadata and S3 object references.

Do not permanently store expiring presigned URLs.

Generate presigned URLs when requested.

The worker must also support images uploaded directly by authorized load testing scripts, even if the frontend did not create the initial metadata record.

Use a consistent object-key and image-ID convention across frontend uploads and load testing utilities.

---

# 14. ECS Fargate Configuration

Initial configuration:

- Launch type: Fargate.
- CPU architecture: x86_64.
- Operating system: Linux.
- CPU per task: 0.25 vCPU.
- Memory per task: 512 MB.
- Initial desired task count: 1.
- Minimum autoscaling capacity: 1.
- Maximum autoscaling capacity: 5.

These are initial values and must be adjusted if testing reveals resource limitations.

The worker must use environment variables for configuration.

Example environment variables:

```text
AWS_REGION
INPUT_BUCKET
OUTPUT_BUCKET
QUEUE_URL
DYNAMODB_TABLE
THUMBNAIL_WIDTH
THUMBNAIL_HEIGHT
JPEG_QUALITY
MAX_IMAGE_BYTES
MAX_IMAGE_PIXELS
LOG_LEVEL
DEMO_PROCESSING_DELAY
```

DEMO_PROCESSING_DELAY must default to zero.

Implement graceful shutdown when the container receives SIGTERM.

The worker must stop accepting new jobs during shutdown and safely finish or release its current job.

Use ECS task protection where appropriate to prevent unnecessary termination of actively processing workers during scale-in.

---

# 15. Automatic Scaling Requirements

Automatic scaling is a mandatory core requirement.

The ECS service must scale based on the SQS CloudWatch metric:

ApproximateNumberOfMessagesVisible

Use AWS Application Auto Scaling with CloudWatch alarms and step scaling policies.

Initial proposed scaling configuration:

- Minimum workers: 1.
- Maximum workers: 5.
- More than 50 visible messages: add 1 worker.
- More than 200 visible messages: add 2 workers.
- More than 500 visible messages: add 4 workers.
- Sustained empty queue: gradually reduce worker capacity.

These thresholds are starting values, not AWS defaults.

Implement correct, non-overlapping step adjustment ranges.

Configure suitable evaluation periods and scaling cooldowns.

Tune scaling thresholds after measuring actual worker throughput.

Scale-in must consider in-flight messages and active processing.

Do not immediately terminate workers simply because the visible queue count reaches zero.

Monitor:

- ApproximateNumberOfMessagesVisible.
- ApproximateNumberOfMessagesNotVisible.
- ApproximateAgeOfOldestMessage.
- ECS desired task count.
- ECS running task count.

The final demonstration must prove that ECS scales from one worker to multiple workers automatically and eventually returns to minimum capacity without manually changing the desired task count.

An optional future improvement is backlog-per-worker target tracking. However, the official queue-depth-based scaling requirement must be implemented first.

---

# 16. Backend API Requirements

Use API Gateway HTTP API and Python Lambda functions.

Required API endpoints:

```text
POST /uploads
POST /uploads/batch
GET /images
GET /images/{imageId}
GET /images/{imageId}/thumbnail
GET /batches/{batchId}
GET /metrics
GET /failures
```

## POST /uploads

Creates an image job and returns a presigned upload URL.

## POST /uploads/batch

Creates multiple image jobs and returns presigned upload URLs.

Enforce bounded batch sizes and allow the client to request URLs in chunks.

## GET /images

Returns paginated image metadata.

## GET /images/{imageId}

Returns the current status and metadata of a specific image.

## GET /images/{imageId}/thumbnail

Returns a short-lived presigned GET URL for a completed thumbnail.

## GET /batches/{batchId}

Returns batch-level progress, including:

- Total jobs.
- Pending jobs.
- Processing jobs.
- Completed jobs.
- Retrying jobs.
- Failed jobs.
- Completion percentage.

## GET /metrics

Returns actual AWS monitoring information, including:

- Queue depth.
- In-flight messages.
- Running ECS tasks.
- Desired ECS tasks.
- DLQ message count.
- CPU utilization.
- Memory utilization.
- Processing throughput.
- Historical scaling information.

Account for CloudWatch metric publication delays.

## GET /failures

Returns paginated failed job records and associated error information.

All APIs must implement input validation, error handling, appropriate HTTP status codes, pagination where required and restricted access.

Implement authentication or secure restricted demonstration access.

Do not expose an unrestricted public API capable of generating unlimited upload URLs.

---

# 17. React Dashboard Requirements

The frontend must be professional, responsive and suitable for a technical project demonstration.

Use React, TypeScript, Vite and Tailwind CSS.

Use a consistent dashboard layout with sidebar navigation.

## Page 1: Overview

Display:

- Total uploaded images.
- Completed images.
- Pending images.
- Processing images.
- Failed images.
- Active workers.
- Current queue depth.
- Processing success rate.
- Recent activity.
- Batch progress.

## Page 2: Upload Images

Provide:

- Drag-and-drop upload.
- Single image upload.
- Multiple image upload.
- File selection.
- File validation.
- Upload progress.
- Batch identification.
- Processing progress.
- Upload error handling.

Images must be uploaded directly to S3 using presigned URLs.

## Page 3: Image Gallery

Display:

- Original image preview.
- Generated thumbnail preview.
- Filename.
- Processing status.
- Original dimensions.
- Thumbnail dimensions.
- Original file size.
- Thumbnail file size.
- Compression or size reduction percentage.
- Processing latency.
- Worker ID.
- Upload timestamp.
- Completion timestamp.
- Download thumbnail button.

Allow filtering by processing status and batch.

## Page 4: System Monitoring

Display actual system metrics:

- SQS queue depth over time.
- In-flight messages.
- ECS running task count.
- ECS desired task count.
- CPU utilization.
- Memory utilization.
- Processing throughput.
- DLQ message count.
- Queue age.
- Scaling activity.

Do not hard-code production monitoring data.

Clearly distinguish development mock data from actual AWS metrics.

## Page 5: Failed Jobs

Display:

- Failed image name.
- Image ID.
- Batch ID.
- Error message.
- Error category.
- Number of attempts.
- Failure timestamp.
- Associated worker information.
- DLQ status where available.

## Page 6: Load Testing and Benchmarks

Display:

- Load test batch ID.
- Number of images uploaded.
- Upload concurrency.
- Successful uploads.
- Failed uploads.
- Completed processing jobs.
- Failed processing jobs.
- Batch completion time.
- Throughput.
- Average processing latency.
- P95 latency.
- Peak worker count.
- Peak queue depth.
- Benchmark comparison charts.

Initially, this page may display results generated by the external Python load testing utilities.

An authenticated and bounded mechanism to initiate load tests from the dashboard may be added later.

Do not run long-duration load tests inside a synchronous Lambda request.

---

# 18. CloudWatch and Observability Requirements

Create CloudWatch log groups and dashboards through Terraform.

Use structured JSON logs.

Example log:

```json
{
  "level": "INFO",
  "event": "IMAGE_PROCESSED",
  "imageId": "img-101",
  "batchId": "batch-001",
  "workerId": "ecs-task-id",
  "processingTimeMs": 420,
  "originalSize": 5242880,
  "thumbnailSize": 24576
}
```

Required monitoring metrics:

- SQS ApproximateNumberOfMessagesVisible.
- SQS ApproximateNumberOfMessagesNotVisible.
- SQS ApproximateAgeOfOldestMessage.
- SQS NumberOfMessagesSent.
- SQS NumberOfMessagesReceived.
- SQS NumberOfMessagesDeleted.
- DLQ visible message count.
- ECS CPU utilization.
- ECS memory utilization.
- ECS running task count.
- ECS desired task count.
- Processing latency.
- Processing throughput.
- Processing error count.

Use ECS Container Insights or another appropriate mechanism for task-count monitoring.

Record the associated costs of optional monitoring features.

Create CloudWatch Logs Insights queries to:

- Identify failed jobs.
- Retrieve processing logs for an image.
- Calculate average processing latency.
- Calculate P95 processing latency.
- Count processed images per worker.
- Compare worker activity.
- Investigate retries and errors.

Create CloudWatch alarms for:

- High queue depth.
- Sustained empty queue.
- DLQ messages.
- Excessive queue age.
- Abnormal processing failures where practical.

Use a short configurable log retention period for the academic environment.

---

# 19. Terraform Infrastructure Requirements

Terraform is mandatory for this project.

All major AWS infrastructure must be provisioned through Terraform.

Do not create resources manually through the AWS console and treat them as the final infrastructure implementation.

Terraform must manage:

- VPC.
- Subnets.
- Internet Gateway.
- Route tables.
- Security groups.
- S3 input bucket.
- S3 output bucket.
- S3 encryption.
- S3 public access block.
- S3 CORS configuration.
- S3 event notifications.
- SQS Standard queue.
- SQS Dead-Letter Queue.
- SQS queue policies.
- SQS redrive policies.
- DynamoDB table.
- DynamoDB indexes.
- ECR repository.
- ECS cluster.
- ECS task definition.
- ECS service.
- ECS task execution role.
- ECS task role.
- Lambda execution roles.
- Lambda functions.
- API Gateway.
- Application Auto Scaling target.
- Auto Scaling policies.
- CloudWatch alarms.
- CloudWatch log groups.
- CloudWatch dashboards.
- GitHub OIDC provider or appropriate existing-provider reference.
- GitHub deployment IAM role.
- AWS Budget configuration where supported and appropriate.

Use:

- Terraform variables.
- Terraform outputs.
- Resource tagging.
- Consistent naming conventions.
- Version constraints.
- Provider version constraints.
- Explicit dependencies where required.
- Reusable modules where beneficial.
- Environment-specific configuration.

Initial AWS region:

ap-south-1

Make the region configurable.

Use a project prefix such as pixelflow-dev.

Apply consistent tags:

```text
Project = PixelFlow
Environment = dev
ManagedBy = Terraform
```

Do not commit Terraform state files, sensitive tfvars files, credentials or generated plans containing sensitive information.

For team development, use an appropriately secured remote state backend with locking. A local state backend is acceptable for an initial single-developer environment.

If a remote backend is used, document its bootstrap and cleanup separately.

Handle the initial ECR and ECS deployment dependency correctly. The ECR repository must exist and contain a valid worker image before ECS attempts to launch the worker.

Use a deliberate infrastructure bootstrap sequence rather than allowing ECS to repeatedly fail because an image does not exist.

Configure Terraform lifecycle behavior appropriately for ECS desired count so Terraform does not override Application Auto Scaling decisions.

Define how task definition revisions are managed by Terraform and CI/CD to prevent unintended deployment rollback.

Required Terraform commands:

```bash
terraform fmt
terraform init
terraform validate
terraform plan
terraform apply
terraform destroy
```

The final infrastructure must be reproducible from the repository.

---

# 20. CI/CD Requirements

Use GitHub Actions.

Implement continuous integration and continuous deployment.

## Continuous Integration

On pull requests and relevant pushes:

1. Install dependencies.
2. Run Python unit tests.
3. Run image processing tests.
4. Run code quality checks.
5. Validate Terraform formatting.
6. Run Terraform validation.
7. Build the Docker image.
8. Perform appropriate dependency or container security checks.

A failing test must prevent deployment.

## Continuous Deployment

On an approved push to the deployment branch:

1. Authenticate to AWS using GitHub OIDC.
2. Obtain temporary AWS credentials.
3. Authenticate to Amazon ECR.
4. Build the worker Docker image.
5. Tag the image using the Git commit SHA.
6. Push the image to ECR.
7. Register a new ECS task definition revision.
8. Update the ECS service.
9. Wait for deployment stability.
10. Report deployment success or failure.

Configure ECS deployment failure detection and rollback where appropriate.

Do not store permanent AWS access keys in GitHub Secrets.

Use repository- and branch-restricted OIDC trust policies.

Terraform infrastructure changes should have a separate plan and controlled apply workflow or documented manual approval process.

Do not automatically destroy infrastructure through an unrestricted CI workflow.

## CI/CD Demonstration

Change the thumbnail dimensions from 300 × 300 to 150 × 150.

Push the change to GitHub.

Demonstrate:

- GitHub Actions workflow execution.
- Automated tests passing.
- New Docker image creation.
- New ECR image tag.
- New ECS task definition revision.
- ECS rolling deployment.
- New image uploads producing 150 × 150 maximum thumbnails.

---

# 21. Security Requirements

Security is mandatory throughout the project.

Implement:

- Private S3 buckets.
- S3 Block Public Access.
- Encryption at rest.
- HTTPS communication.
- Short-lived presigned URLs.
- Least-privilege IAM policies.
- Separate ECS task and task execution roles.
- Separate Lambda execution permissions.
- GitHub OIDC authentication.
- API access control.
- API throttling.
- Input validation.
- Maximum image size restrictions.
- Maximum decoded pixel restrictions.
- Restricted S3 CORS.
- No inbound access to worker containers.
- No hard-coded AWS credentials.
- No credentials embedded in Docker images.
- No credentials committed to Git.
- No sensitive information in application logs.

The ECS task execution role must handle infrastructure-level operations such as ECR image pulling and CloudWatch logging.

The ECS task role must handle application-level operations such as:

- Reading original images from S3.
- Writing thumbnails to S3.
- Receiving SQS messages.
- Deleting successfully processed messages.
- Extending message visibility where required.
- Updating DynamoDB metadata.

Use temporary AWS credentials or an AWS CLI profile for local development.

Do not expose AWS credentials to the React frontend.

---

# 22. Load Testing Requirements

Load testing is a major project requirement.

I must be able to demonstrate the system handling hundreds or thousands of image uploads and automatically scaling its workers.

Do not require me to manually select or download thousands of images.

Create automated Python utilities to generate test datasets.

## Valid Image Generator

Generate configurable numbers of valid images.

Support:

- 100 images.
- 500 images.
- 1,000 images.
- 2,000 images.
- Configurable image dimensions.
- Configurable image formats.
- Configurable image complexity.
- Reproducible random seeds.

Generate a mixture of landscape, portrait and square images.

Include realistic or textured images for performance benchmarks.

Solid-color synthetic images may be used for functional tests but must not be treated as representative high-resolution photography workloads.

## Corrupted Image Generator

Generate:

- Random binary files.
- Empty files.
- Truncated JPEG files.
- Text files with JPG extensions.
- Invalid image headers.

## Concurrent Upload Utility

Use Python concurrent.futures or an appropriate equivalent.

Support configurable upload concurrency.

Example:

```text
Number of images: 1000
Concurrent upload threads: 25
Batch ID: generated UUID
```

Record:

- Upload start time.
- Upload completion time.
- Upload duration.
- Successful uploads.
- Failed uploads.
- Upload throughput.
- Individual upload errors.

## Two Load Testing Modes

### Mode A: Direct S3 Pipeline Test

Upload images directly to S3 using authorized AWS credentials.

This tests the core pipeline:

S3 → SQS → ECS → S3 → DynamoDB

### Mode B: End-to-End Application Test

Request presigned URLs from the backend API and upload images using those URLs.

This tests the complete application:

API Gateway → Lambda → S3 → SQS → ECS → DynamoDB → Status API

Both modes must be implemented and clearly documented.

## Benchmark Result Collector

Create a utility that monitors the processing status of all images belonging to a batch.

Collect actual processing results and AWS metrics.

Export results into CSV and JSON.

Do not treat upload completion as processing completion.

A batch is complete only when all expected jobs reach terminal states or a clearly reported benchmark timeout occurs.

---

# 23. Performance Benchmarking Requirements

Conduct controlled experiments.

## Experiment LT-01

- 100 images.
- Fixed capacity of one worker.
- Establish basic workload performance.

## Experiment LT-02

- 500 images.
- Fixed capacity of one worker.
- Measure increasing queue backlog.

## Experiment LT-03

- 1,000 images.
- Fixed capacity of one worker.
- Establish the main performance baseline.

## Experiment LT-04

- 1,000 images.
- Automatic scaling from one to five workers.
- Measure scaling performance.

## Experiment LT-05

- 1,000 images.
- Fixed capacity of five workers.
- Compare against autoscaling and single-worker capacity.

## Experiment LT-06

- 2,000 images.
- Automatic scaling from one to five workers.
- Demonstrate larger workload handling.

## Experiment LT-07

- 500 images.
- Stop an ECS worker during processing.
- Demonstrate recovery and eventual job completion.

## Experiment LT-08

- 1,000 valid images.
- 10 corrupted images.
- Demonstrate mixed-workload reliability and DLQ handling.

## Experiment LT-09

- Replay selected S3 event messages.
- Demonstrate idempotent processing.

## Experiment LT-10

- 1,000 images uploaded through the presigned URL API.
- Demonstrate end-to-end application performance.

For fair comparisons:

- Use identical datasets.
- Use identical worker CPU and memory configurations.
- Use identical image processing settings.
- Use consistent upload concurrency.
- Use unique batch IDs.
- Ensure previous experiments have finished.
- Record initial worker capacity.
- Disable scaling for fixed-capacity experiments.
- Repeat important benchmarks where practical.

Measure:

- Upload throughput.
- Total batch completion time.
- Processing throughput.
- Average processing latency.
- P50 latency.
- P95 latency.
- Maximum latency.
- Queue waiting time.
- Peak queue depth.
- Peak worker count.
- Scaling response time.
- Successful processing count.
- Failed processing count.
- Retry count.
- Success rate.
- Estimated AWS cost per batch.

Distinguish processing latency from end-to-end latency.

Processing latency measures the actual worker processing operation.

End-to-end latency measures the time from successful image upload to terminal processing status.

Calculate:

Speedup = Single-worker completion time / Comparison completion time

Time reduction percentage = ((Baseline time - Comparison time) / Baseline time) × 100

Throughput = Successfully processed images / Elapsed processing duration

Generate graphs comparing:

- Single worker versus autoscaling.
- Single worker versus fixed five workers.
- Queue depth versus time.
- ECS worker count versus time.
- Throughput versus worker count.
- Processing latency across experiments.

Never fabricate benchmark results.

All reported measurements must come from actual executed tests.

---

# 24. Controlled Autoscaling Demonstration Mode

Image processing may finish faster than CloudWatch alarms and ECS task startup.

This can make it difficult to demonstrate scaling during a short classroom presentation.

First attempt to create a sufficiently large and realistic workload.

If necessary, implement an optional DEMO_PROCESSING_DELAY environment variable.

For example, a value of 2 introduces an artificial two-second delay per image.

The default value must be zero.

Clearly distinguish:

- Genuine performance benchmarks.
- Artificially delayed demonstration workloads.

Do not present artificial-delay results as natural image processing performance.

The demonstration mode exists only to make the queue backlog and scaling lifecycle observable.

---

# 25. Repository Structure

Use a monorepo with a clear separation of concerns.

```text
pixelflow/
|
|-- frontend/
|   |-- src/
|   |   |-- components/
|   |   |-- pages/
|   |   |-- hooks/
|   |   |-- services/
|   |   |-- types/
|   |   |-- utils/
|   |   |-- App.tsx
|   |   |-- main.tsx
|   |-- package.json
|   |-- vite.config.ts
|   |-- .env.example
|
|-- backend/
|   |-- handlers/
|   |   |-- upload_handler.py
|   |   |-- batch_handler.py
|   |   |-- status_handler.py
|   |   |-- metrics_handler.py
|   |   |-- failure_handler.py
|   |-- services/
|   |-- utils/
|   |-- requirements.txt
|
|-- worker/
|   |-- worker.py
|   |-- image_processor.py
|   |-- queue_service.py
|   |-- storage_service.py
|   |-- database.py
|   |-- config.py
|   |-- logger.py
|   |-- requirements.txt
|   |-- Dockerfile
|   |-- .dockerignore
|
|-- terraform/
|   |-- main.tf
|   |-- providers.tf
|   |-- versions.tf
|   |-- variables.tf
|   |-- outputs.tf
|   |-- locals.tf
|   |-- network.tf
|   |-- s3.tf
|   |-- sqs.tf
|   |-- dynamodb.tf
|   |-- iam.tf
|   |-- ecr.tf
|   |-- ecs.tf
|   |-- autoscaling.tf
|   |-- cloudwatch.tf
|   |-- api.tf
|   |-- lambda.tf
|   |-- oidc.tf
|   |-- budget.tf
|   |-- terraform.tfvars.example
|
|-- load-testing/
|   |-- generate_images.py
|   |-- generate_corrupted.py
|   |-- direct_s3_test.py
|   |-- api_load_test.py
|   |-- benchmark.py
|   |-- collect_metrics.py
|   |-- generate_report.py
|   |-- results/
|
|-- tests/
|   |-- unit/
|   |-- integration/
|   |-- fixtures/
|
|-- scripts/
|   |-- bootstrap/
|   |-- deployment/
|   |-- cleanup/
|
|-- docs/
|   |-- architecture.md
|   |-- architecture-diagram.svg
|   |-- api-documentation.md
|   |-- infrastructure.md
|   |-- security.md
|   |-- testing.md
|   |-- benchmark-results.md
|   |-- demonstration-guide.md
|   |-- viva-preparation.md
|   |-- cleanup-guide.md
|   |-- evidence/
|
|-- .github/
|   |-- workflows/
|       |-- ci.yml
|       |-- deploy-worker.yml
|       |-- terraform-plan.yml
|
|-- .gitignore
|-- .env.example
|-- README.md
|-- PROJECT_SPEC.md
|-- PROGRESS.md
```

This structure may evolve as the project develops.

Avoid unnecessary abstraction and excessive boilerplate.

---

# 26. Development Phases

Implement the project using the following ten phases.

Each phase must include:

- Objective.
- Concepts and prerequisites.
- Implementation plan.
- Files created or modified.
- Explanation of important code.
- Commands required to run the implementation.
- Testing procedures.
- Expected results.
- Troubleshooting guidance.
- Evidence collection.
- Completion criteria.

Do not mark a phase as complete until its required tests pass.

---

# PHASE 1 — Local Image Processing

## Objective

Develop and test the image processing logic independently of AWS.

## Implementation

1. Initialize the Git repository.
2. Create the initial repository structure.
3. Configure a Python virtual environment.
4. Install Pillow and Pytest.
5. Implement image reading.
6. Extract image metadata.
7. Implement thumbnail generation.
8. Preserve aspect ratio.
9. Implement EXIF orientation correction.
10. Handle image transparency.
11. Implement corrupted image detection.
12. Implement file-size and pixel-count restrictions.
13. Implement processing latency measurement.
14. Create valid image generation scripts.
15. Create corrupted image generation scripts.
16. Write unit tests.

## Testing

Test:

- Landscape JPEG.
- Portrait JPEG.
- Square JPEG.
- PNG.
- WebP.
- Transparent PNG.
- Small image.
- Large image.
- Empty file.
- Corrupted image.
- Text file renamed to JPG.
- Truncated JPEG.
- Unsupported image format.
- Excessive decoded pixel count.
- Batch of 100 valid images.

## Expected Result

A standalone Python image processing module that accepts image data and returns thumbnail data and metadata.

No AWS resources are required.

## Completion Criteria

- All mandatory image processing tests pass.
- Thumbnails preserve aspect ratio.
- Invalid images are rejected safely.
- Original images remain unchanged.
- Processing metadata is generated.
- Unit tests are documented.

---

# PHASE 2 — Event-Driven AWS Infrastructure

## Objective

Provision the foundational S3 and SQS infrastructure through Terraform.

## Implementation

1. Configure AWS CLI access securely.
2. Verify the AWS account and deployment region.
3. Initialize Terraform.
4. Create input and output S3 buckets.
5. Configure bucket security.
6. Create SQS Standard queue.
7. Create Dead-Letter Queue.
8. Configure redrive policy.
9. Configure SQS resource policy.
10. Configure S3 event notifications.
11. Configure Terraform outputs.
12. Configure budget alerts.
13. Document resource names and dependencies.

## Testing

- Upload one image to S3 and inspect the generated event.
- Upload ten images and verify event delivery.
- Inspect SQS message contents.
- Verify the correct bucket and object key.
- Upload an object to the output bucket and verify no processing event is generated.
- Receive a message without deleting it.
- Verify message visibility timeout behavior.
- Repeatedly receive a dedicated test message without deleting it and verify DLQ redrive.
- Verify private bucket configuration.
- Run Terraform plan again and inspect for unexpected drift.

Use isolated test messages for visibility timeout and DLQ experiments.

Clean up test messages before proceeding.

## Expected Result

S3 uploads automatically generate SQS messages.

No image processing worker is running yet.

## Completion Criteria

- Terraform successfully provisions the required resources.
- S3 event notifications work.
- SQS and DLQ configuration works.
- No recursive event generation occurs.
- Infrastructure is reproducible.

---

# PHASE 3 — Local AWS-Connected Worker

## Objective

Connect the local Python worker to the AWS event-driven infrastructure.

## Implementation

1. Configure Boto3.
2. Implement SQS long polling.
3. Parse S3 event notifications.
4. Decode S3 object keys correctly.
5. Download original images.
6. Invoke the Phase 1 image processing module.
7. Upload generated thumbnails.
8. Delete successfully processed SQS messages.
9. Implement exception handling.
10. Implement basic structured logging.
11. Handle S3 test events and malformed messages.

## Testing

- Upload one valid image.
- Verify thumbnail generation in the output bucket.
- Upload 50 valid images.
- Stop the local worker.
- Upload images while the worker is stopped.
- Verify messages accumulate in SQS.
- Restart the worker.
- Verify queued jobs are processed.
- Upload corrupted images.
- Verify processing failures and retries.
- Terminate the worker during processing.
- Verify unacknowledged messages become available again.

## Expected Result

```text
S3 Input → SQS → Local Python Worker → S3 Output
```

## Completion Criteria

- Complete core pipeline works.
- Successful messages are acknowledged.
- Failed messages are not incorrectly acknowledged.
- Worker restarts do not permanently lose tested jobs.
- Generated thumbnails are correct.

---

# PHASE 4 — Metadata and Fault Tolerance

## Objective

Introduce persistent job state and distributed processing reliability.

## Implementation

1. Provision DynamoDB using Terraform.
2. Define image IDs and batch IDs.
3. Implement metadata creation.
4. Implement processing status transitions.
5. Record image dimensions and file sizes.
6. Record processing latency.
7. Record worker identity.
8. Record retry attempts.
9. Implement conditional processing claims.
10. Implement expiring processing leases.
11. Implement deterministic output keys.
12. Implement conditional completion updates.
13. Implement DLQ reconciliation.
14. Implement visibility timeout extension where required.

## Testing

- Upload a valid image and verify COMPLETED status.
- Upload a corrupted image and verify retry information.
- Exhaust retries and verify DLQ handling.
- Verify terminal FAILED status through reconciliation.
- Replay a previously processed event.
- Verify no duplicate logical job.
- Run two local workers against duplicate events.
- Verify conditional claims prevent conflicting updates.
- Terminate a worker during processing.
- Verify lease expiry and job recovery.
- Upload a mixed batch of valid and corrupted images.

## Expected Result

Every image has persistent, traceable processing metadata.

## Completion Criteria

- DynamoDB metadata is accurate.
- Duplicate events are safely handled.
- Failed jobs are traceable.
- Processing claims recover after worker failure.
- Retry and DLQ behavior is demonstrated.

---

# PHASE 5 — Docker, ECR and ECS Fargate

## Objective

Deploy the processing worker as a cloud-hosted containerized service.

## Implementation

1. Create the Dockerfile.
2. Create the Docker ignore file.
3. Build the Docker image.
4. Test the container locally.
5. Provision networking through Terraform.
6. Provision ECR.
7. Push the initial worker image.
8. Provision ECS IAM roles.
9. Provision the ECS cluster.
10. Create the task definition.
11. Create the ECS Fargate service.
12. Configure environment variables.
13. Configure CloudWatch container logging.
14. Implement graceful shutdown.

Use fixed capacity of one worker initially.

Do not implement autoscaling yet.

## Testing

- Build the Docker image successfully.
- Run the worker container locally.
- Verify the container processes AWS messages.
- Push the image to ECR.
- Verify the ECS task reaches RUNNING state.
- Stop the local worker.
- Upload images and verify ECS processes them.
- Upload 100 images.
- Stop an ECS task manually.
- Verify ECS launches a replacement task.
- Verify application credentials come from the ECS task role.

## Expected Result

The processing pipeline runs independently on AWS.

## Completion Criteria

- ECS worker is operational.
- ECR contains the worker image.
- All infrastructure is managed through Terraform.
- Worker self-healing is demonstrated.
- No permanent AWS credentials exist inside the container.

---

# PHASE 6 — CloudWatch Monitoring and Observability

## Objective

Make system behavior measurable before implementing autoscaling.

## Implementation

1. Configure CloudWatch log groups.
2. Implement structured JSON logging.
3. Include image IDs, batch IDs and worker IDs.
4. Create a CloudWatch dashboard.
5. Monitor queue depth.
6. Monitor in-flight messages.
7. Monitor queue age.
8. Monitor DLQ message count.
9. Monitor ECS CPU and memory.
10. Monitor ECS running and desired task counts.
11. Record processing throughput.
12. Record processing latency.
13. Create Logs Insights queries.
14. Configure relevant error alarms.

## Testing

- Upload a batch of 100 images.
- Verify queue metrics.
- Verify ECS utilization metrics.
- Verify processing logs.
- Upload corrupted images.
- Verify failure logs.
- Verify DLQ metrics.
- Query average processing latency.
- Query P95 latency.
- Query processed image count per worker.

## Expected Result

A working CloudWatch dashboard with real AWS monitoring data.

## Completion Criteria

- Important system components are observable.
- Processing errors are traceable.
- Worker activity is measurable.
- Benchmark metrics can be collected.
- Monitoring infrastructure is provisioned through Terraform.

---

# PHASE 7 — Auto Scaling and Load Testing

## Objective

Implement and demonstrate horizontal scalability based on queue depth.

## Implementation

1. Create Application Auto Scaling target.
2. Configure minimum and maximum ECS capacity.
3. Create SQS queue-depth CloudWatch alarms.
4. Implement step scaling policies.
5. Configure scaling cooldowns.
6. Implement safe scale-in behavior.
7. Implement active-task protection where appropriate.
8. Create automated dataset generation scripts.
9. Create concurrent direct-S3 upload script.
10. Create benchmark collector.
11. Create benchmark result export.
12. Create comparison graphs.
13. Implement optional demonstration delay.

## Testing

Execute the controlled benchmark experiments defined in this document.

At minimum:

- 100 images with one worker.
- 500 images with one worker.
- 1,000 images with one worker.
- 1,000 images with autoscaling.
- 1,000 images with five fixed workers.
- 2,000 images with autoscaling.
- Worker crash during processing.
- Mixed valid and corrupted workload.

## Expected Result

- Queue backlog increases during heavy upload activity.
- CloudWatch detects increased queue depth.
- ECS desired capacity increases automatically.
- Additional workers start.
- Multiple workers process images concurrently.
- Queue backlog decreases.
- ECS capacity eventually scales down.

## Completion Criteria

- Automatic scale-out is demonstrated.
- Automatic scale-in is demonstrated.
- Multiple workers process jobs.
- Actual benchmark results are collected.
- Fixed-capacity and autoscaling configurations are compared.
- Scaling evidence is saved.

This is the most important technical milestone of the project.

---

# PHASE 8 — Backend API and React Dashboard

## Objective

Build the complete user-facing application.

## Implementation

1. Provision API Gateway through Terraform.
2. Provision Lambda functions.
3. Implement presigned upload URL generation.
4. Implement single-image upload API.
5. Implement batch upload API.
6. Implement image status API.
7. Implement gallery API.
8. Implement thumbnail download API.
9. Implement batch progress API.
10. Implement metrics API.
11. Implement failed jobs API.
12. Configure API access control.
13. Configure S3 CORS.
14. Initialize React and TypeScript.
15. Configure Tailwind CSS.
16. Build overview page.
17. Build image upload page.
18. Build image gallery.
19. Build monitoring dashboard.
20. Build failed jobs page.
21. Build load testing and benchmark page.
22. Implement periodic status polling.
23. Implement error handling and loading states.
24. Implement end-to-end API load testing.

## Testing

- Upload one image through React.
- Verify upload progress.
- Verify processing status.
- Verify thumbnail display.
- Verify thumbnail download.
- Upload multiple images.
- Verify batch progress.
- Refresh the browser during processing.
- Verify persistent status.
- Upload corrupted images.
- Verify failure information.
- Verify expired URL handling.
- Verify dashboard metrics against AWS.
- Verify restricted API access.
- Execute a 1,000-image end-to-end API load test.

## Expected Result

A complete React application connected to the actual AWS processing pipeline.

## Completion Criteria

- Users can upload and retrieve thumbnails.
- Batch progress is accurate.
- Failed jobs are visible.
- Actual AWS metrics are displayed.
- Frontend and backend integration tests pass.
- End-to-end load testing works.

---

# PHASE 9 — CI/CD and Security Review

## Objective

Automate worker deployment and complete the security review.

## Implementation

1. Create GitHub Actions CI workflow.
2. Configure automated Python tests.
3. Configure Terraform validation.
4. Configure GitHub OIDC.
5. Create deployment IAM role.
6. Configure Docker build.
7. Configure ECR authentication.
8. Push commit-tagged Docker images.
9. Register ECS task definition revisions.
10. Implement ECS rolling deployment.
11. Implement deployment stability checks.
12. Configure failure detection and rollback.
13. Review IAM permissions.
14. Scan the repository for credentials.
15. Review S3 security.
16. Review API access control.
17. Review dependency security.
18. Review Terraform state security.

## Testing

- Push valid worker code.
- Verify successful CI/CD execution.
- Push code containing a failing test.
- Verify deployment is prevented.
- Change thumbnail dimensions.
- Verify new ECR image.
- Verify new ECS task definition revision.
- Verify rolling deployment.
- Verify new images use updated dimensions.
- Test a controlled deployment failure.
- Verify failure detection or rollback.
- Verify no hard-coded credentials.
- Run Terraform plan and verify it does not unintentionally roll back the deployment.

## Expected Result

The worker can be tested, built and deployed automatically from GitHub.

## Completion Criteria

- CI/CD pipeline works.
- GitHub uses temporary AWS credentials.
- Automated tests protect deployment.
- Deployment revisions are traceable.
- Security requirements are satisfied.

---

# PHASE 10 — Integration Testing, Documentation and Cleanup

## Objective

Prepare the project for final academic evaluation.

## Implementation

1. Execute full system integration tests.
2. Execute final load tests.
3. Execute fault tolerance tests.
4. Execute worker recovery tests.
5. Execute duplicate event tests.
6. Execute security checks.
7. Collect benchmark results.
8. Generate comparison graphs.
9. Create the final architecture diagram.
10. Complete README documentation.
11. Complete API documentation.
12. Complete Terraform documentation.
13. Complete testing documentation.
14. Complete demonstration guide.
15. Prepare viva questions and answers.
16. Collect screenshots and logs.
17. Document AWS cost considerations.
18. Prepare infrastructure cleanup procedures.
19. Export all evaluation evidence.
20. Destroy project infrastructure after the final demonstration.
21. Verify resource deletion.

## Expected Result

A fully documented, reproducible and demonstrable cloud project.

## Completion Criteria

- All official project requirements are implemented.
- All mandatory test cases pass.
- Actual scaling evidence exists.
- Benchmark results are documented.
- CI/CD evidence exists.
- Security review is complete.
- Terraform cleanup evidence is available.
- The repository is submission-ready.

---

# 27. Final Demonstration Requirements

I must be able to demonstrate every major project component individually.

Prepare the system for the following demonstration sequence.

## Demonstration 1: Terraform Provisioning

Show:

- Terraform source code.
- Terraform plan.
- Terraform apply output.
- Provisioned AWS resources.
- Terraform outputs.

## Demonstration 2: Single Image Upload

Upload a photograph through React.

Show:

- Upload progress.
- Processing status.
- Original image.
- Generated thumbnail.
- Image dimensions.
- File size reduction.
- Thumbnail download.

## Demonstration 3: Event-Driven Architecture

Show:

- S3 input bucket.
- S3 event notification configuration.
- SQS queue.
- Actual S3 event message structure.

Use an isolated demonstration message or controlled worker pause so inspecting a message does not interfere with normal processing.

## Demonstration 4: Containerized Processing

Show:

- Dockerfile.
- ECR repository.
- Worker Docker image.
- ECS task definition.
- Running Fargate task.
- Worker logs.

## Demonstration 5: DynamoDB

Show:

- Image metadata.
- Job status.
- Original dimensions.
- Thumbnail dimensions.
- Processing latency.
- Worker ID.
- Retry count.

## Demonstration 6: Batch Processing

Upload 100 images.

Show:

- Batch progress.
- Multiple completed images.
- Queue activity.
- Processing throughput.

## Demonstration 7: Large-Scale Load Testing

Run the 1,000-image load testing utility.

Show:

- Concurrent uploads.
- Upload throughput.
- Queue backlog.
- Batch progress.
- CloudWatch metrics.

## Demonstration 8: Automatic Scale-Out

Show:

- SQS queue-depth increase.
- CloudWatch alarm state.
- Application Auto Scaling activity.
- ECS desired task count increasing.
- Additional running ECS tasks.

Do not manually increase desired capacity during this demonstration.

## Demonstration 9: Parallel Processing

Show structured logs from multiple ECS workers.

Prove that different workers process images from the same batch.

## Demonstration 10: Automatic Scale-In

Show:

- Queue backlog decreasing.
- In-flight messages completing.
- Sustained idle conditions.
- ECS capacity decreasing automatically.
- Service returning to minimum capacity.

## Demonstration 11: Corrupted Image Handling

Upload a mixture of valid and corrupted images.

Show:

- Successful processing of valid images.
- Error detection for corrupted images.
- Retry information.
- DLQ messages.
- Failed job records.

## Demonstration 12: Worker Crash Recovery

Stop an ECS worker during an active workload.

Show:

- Worker termination.
- ECS replacement task.
- Message recovery.
- Eventual job completion.

## Demonstration 13: Idempotency

Replay a previously processed event.

Show:

- Existing logical image job.
- Duplicate event detection.
- No duplicate logical metadata record.
- No conflicting thumbnail output.

## Demonstration 14: Performance Benchmarking

Show measured results comparing:

- Fixed single-worker capacity.
- Automatic scaling.
- Fixed five-worker capacity.

Explain performance differences and scaling overhead.

## Demonstration 15: CI/CD

Push a worker code change.

Show:

- GitHub Actions execution.
- Automated tests.
- Docker build.
- ECR push.
- ECS deployment.
- Updated application behavior.

## Demonstration 16: Security

Show:

- IAM roles.
- Private S3 buckets.
- No public bucket access.
- No hard-coded AWS credentials.
- GitHub OIDC configuration.
- Restricted worker security groups.

## Demonstration 17: Infrastructure Cleanup

After the final demonstration:

- Export evidence.
- Run Terraform destroy.
- Verify project resources are deleted.
- Capture cleanup screenshots and command output.

Prepare a concise demonstration sequence suitable for limited classroom time.

Long-running operations such as autoscaling, retries and rolling deployments may be started early while other components are demonstrated.

Retain timestamped evidence from previous successful tests as a backup.

---

# 28. Official Academic Evaluation Guidelines

The following evaluation guidelines are provided by the institution and must be respected.

1. Teams may consist of one, two or three students. Each use case may be allotted to at most one team per section.

2. Marks bands are guidance. Evaluators award a whole number within the band that best matches the team's work.

3. Demonstration and Viva may be awarded individually to differentiate the contribution of each team member.

4. Solutions built only through the AWS console, without Infrastructure as Code, cannot score above the Needs Improvement band in Criterion 3.

5. Any hard-coded AWS access keys found in the repository cap Criterion 5 at two marks.

6. Students must delete all AWS resources after the final demonstration. Evidence of cleanup counts toward Criterion 7.

The complete official marks distribution and detailed criterion descriptions have not been provided.

Do not invent official marking bands or criterion weights.

---

# 29. Evaluation Evidence Strategy

In addition to the official guidelines, prepare evidence for the following practical evaluation areas.

These are project preparation categories, not an official marks rubric.

## Architecture and Technical Design

Evidence:

- Architecture diagram.
- Component explanations.
- Event flow.
- Scaling architecture.
- Design decisions.
- Service selection justification.

## Functional Implementation

Evidence:

- Working upload application.
- Correct thumbnail generation.
- Metadata storage.
- User-facing gallery.
- Batch processing.

## Infrastructure as Code

Evidence:

- Terraform source code.
- Successful validation.
- Terraform plan.
- Terraform apply.
- Reproducible infrastructure.
- Terraform destroy.

## Scalability and Performance

Evidence:

- 1,000-image load test.
- Queue-depth graphs.
- ECS task-count graphs.
- Automatic scale-out.
- Automatic scale-in.
- Benchmark comparison.

## Security

Evidence:

- IAM roles.
- Least-privilege policies.
- Private S3 buckets.
- Temporary credentials.
- GitHub OIDC.
- No hard-coded keys.

## Reliability and Fault Tolerance

Evidence:

- Corrupted image detection.
- Retry behavior.
- DLQ messages.
- Worker crash recovery.
- Duplicate event handling.

## DevOps and CI/CD

Evidence:

- GitHub Actions workflow.
- Automated tests.
- Docker image build.
- ECR image tags.
- ECS deployment revisions.

## Demonstration and Viva

Evidence:

- Individual understanding of each component.
- Ability to explain architecture.
- Ability to explain failure scenarios.
- Ability to justify design decisions.
- Ability to interpret benchmark results.

## Cleanup

Evidence:

- Terraform destroy output.
- Resource deletion verification.
- Final AWS resource inventory.

---

# 30. Cost Management Requirements

This is a student project with a limited AWS budget.

Prioritize cost-efficient infrastructure.

Use:

- Small Fargate task sizes initially.
- Maximum of five workers initially.
- DynamoDB on-demand capacity.
- SQS long polling.
- Short CloudWatch log retention.
- No Application Load Balancer.
- No NAT Gateway in the academic environment.
- Controlled load testing.
- Configurable infrastructure.
- AWS Budget alerts.

Do not assume AWS services are free.

Do not assume an AWS Budget alert automatically prevents additional spending.

Before provisioning resources, identify expected chargeable services.

Do not execute expensive or unbounded load tests without explicit approval.

Do not leave infrastructure running unnecessarily.

Provide an estimated cost breakdown using current regional pricing when actual deployment planning requires it.

---

# 31. Infrastructure Cleanup Requirements

The institution requires deletion of all AWS resources after the final demonstration.

Before cleanup:

- Export benchmark results.
- Export relevant logs.
- Save screenshots.
- Save architecture documentation.
- Save Terraform configuration.
- Save CI/CD evidence.

Cleanup must account for:

- ECS services and tasks.
- ECS clusters.
- Application Auto Scaling policies.
- CloudWatch alarms.
- CloudWatch dashboards.
- CloudWatch log groups.
- S3 objects and buckets.
- ECR images and repositories.
- DynamoDB tables.
- SQS queues.
- Lambda functions.
- API Gateway.
- IAM roles created for the project.
- VPC resources.
- Security groups.
- Project-specific remote Terraform state resources, where applicable.

S3 buckets and ECR repositories may require emptying before deletion.

Use controlled force-deletion settings only for explicitly disposable development resources.

Never delete unrelated AWS resources.

Run Terraform destroy only after receiving explicit approval.

Verify cleanup using Terraform state and AWS resource inspection.

Capture evidence of successful deletion.

---

# 32. Documentation Requirements

The README must include:

1. Project title.
2. Problem statement.
3. Project objectives.
4. Architecture diagram.
5. Technology stack.
6. AWS service explanations.
7. Repository structure.
8. Prerequisites.
9. Local development instructions.
10. Terraform deployment instructions.
11. Initial ECR and ECS bootstrap instructions.
12. Worker deployment instructions.
13. Frontend setup instructions.
14. API documentation.
15. Image processing workflow.
16. Autoscaling configuration.
17. Fault tolerance design.
18. Security architecture.
19. Load testing instructions.
20. Benchmark results.
21. Monitoring instructions.
22. CI/CD instructions.
23. Final demonstration instructions.
24. Known limitations.
25. Cost considerations.
26. Cleanup instructions.

Create additional technical documentation under the docs directory.

Use Mermaid or another appropriate editable diagram format for architecture documentation.

Maintain a PROGRESS.md file containing:

- Current phase.
- Completed implementation tasks.
- Completed tests.
- Test results.
- Known issues.
- Pending work.
- Design decisions.
- Next steps.

Update PROGRESS.md after each completed phase.

---

# 33. Coding and Engineering Standards

Follow these standards:

- Write readable, maintainable code.
- Use meaningful names.
- Keep modules focused.
- Separate business logic from infrastructure integration.
- Avoid unnecessary abstractions.
- Avoid unnecessary dependencies.
- Use environment-based configuration.
- Implement explicit exception handling.
- Use structured logging.
- Use appropriate type hints.
- Write automated tests.
- Avoid hard-coded resource names.
- Avoid hard-coded AWS credentials.
- Avoid silent failures.
- Avoid fabricated metrics.
- Avoid unfinished placeholder implementations being presented as completed features.
- Avoid unnecessary technologies.

Do not introduce Kubernetes, Kafka, Redis, an Application Load Balancer, additional databases or AI functionality unless explicitly requested and technically justified.

The project should remain focused on the official problem statement.

---

# 34. Instructions for AI Coding Agents

Follow these instructions throughout the project.

## Incremental Development

Implement only the current approved phase.

Do not generate all ten phases simultaneously.

Do not introduce future-phase dependencies unless they are genuinely required.

At the beginning of each phase:

1. Explain the objective.
2. Explain the architecture involved.
3. Explain the concepts being introduced.
4. Present the implementation plan.
5. Identify files to create or modify.
6. Identify required dependencies.
7. Identify potential AWS costs.
8. Explain how the phase will be tested.

During implementation:

- Inspect existing repository files before making changes.
- Preserve working functionality.
- Avoid overwriting unrelated code.
- Explain important architectural decisions.
- Use simple implementations where possible.
- Keep code understandable for a student.
- Provide exact commands and file paths.
- Explain relevant AWS permissions.
- Explain how to verify each component.

After implementation:

1. Run appropriate local tests.
2. Report actual test results.
3. Identify any failed tests.
4. Explain unresolved issues.
5. Provide manual verification steps.
6. Specify expected outputs.
7. Update documentation.
8. Update PROGRESS.md.
9. Recommend the next phase.
10. Wait for approval before proceeding.

## AWS Safety

Do not execute terraform apply without explicit approval.

Do not execute terraform destroy without explicit approval.

Do not deploy chargeable infrastructure without identifying the resources and expected costs.

Do not execute large load tests without explicit approval.

Do not access or expose AWS secrets.

Do not delete unrelated cloud resources.

Verify the AWS account, region and resource naming before performing infrastructure operations.

## Testing Honesty

Do not claim that code works unless it has been tested or clearly label it as unverified.

Distinguish between:

- Code written.
- Local tests executed.
- AWS integration tests executed.
- Actual deployment verified.
- Simulated results.
- Actual measured benchmark results.

If AWS credentials, Docker, Terraform or other prerequisites are unavailable, explain the blocker and provide the exact verification steps I need to execute.

## Teaching Requirements

Explain important concepts from fundamentals.

I must be able to explain the project during a viva.

For every major AWS service, explain:

- What the service does.
- Why it is required.
- How it integrates with other services.
- What would happen if it were unavailable.
- How it is configured through Terraform.
- How it can be tested.
- How it can be demonstrated.

Do not merely generate code without explaining its purpose.

---

# 35. Definition of Done

The project is considered complete only when:

- Users can upload images through React.
- Images are uploaded directly to private S3 storage.
- S3 generates SQS events automatically.
- ECS Fargate workers consume SQS messages.
- Workers generate correct thumbnails.
- Thumbnails are stored in S3.
- DynamoDB stores accurate metadata.
- Corrupted images are handled safely.
- Retry and DLQ behavior works.
- Worker crash recovery is demonstrated.
- Duplicate events are handled safely.
- ECS scales automatically based on SQS queue depth.
- ECS scales down after processing completes.
- Actual CloudWatch monitoring is available.
- A 1,000-image load test has been executed.
- Performance benchmarks have been collected.
- CI/CD automatically deploys the worker.
- GitHub authenticates through OIDC.
- No permanent AWS credentials are committed.
- Infrastructure is provisioned through Terraform.
- Documentation is complete.
- All official requirements are satisfied.
- Final demonstration evidence is collected.
- Infrastructure cleanup is completed after evaluation.

---

# 36. Initial Task

Begin with Phase 1: Local Image Processing.

First:

1. Inspect the current working directory.
2. Identify existing files and project configuration.
3. Explain the Phase 1 implementation plan.
4. Propose the initial repository structure.
5. Explain the required Python dependencies.
6. Explain the image processing logic.
7. Implement the local image processing module.
8. Implement valid and corrupted image generators.
9. Implement automated unit tests.
10. Explain how to execute and verify every test.

Do not provision AWS infrastructure yet.

Do not implement React yet.

Do not implement ECS yet.

Do not proceed to Phase 2 until Phase 1 is completed, tested and approved.

The final objective is to build PixelFlow as a demonstrably scalable, fault-tolerant, secure, observable and automatically deployed event-driven cloud application.