# PixelFlow 2.0 · AWS Cost Estimate & FinOps Analysis (`ap-south-1` Mumbai)

This document quantifies PixelFlow infrastructure and operating costs in **AWS `ap-south-1` (Mumbai)** across three workload profiles and compares architectural cost levers implemented in PixelFlow 2.0: **`ECONOMY` vs. `ISOLATED` VPC**, **`AUTO_WARM` (`min=1`) vs. `AUTO_ZERO` (`min=0`)**, and **`ON_DEMAND` vs. `MIXED_SPOT` (`FARGATE` + `FARGATE_SPOT`)**.

> [!NOTE]
> All unit prices below are illustrative ap-south-1 public reference rates (in USD, excluding Free Tier credits where full run-rate matters, and calling out budget protection via the $5/month actual-spend AWS Budget at 80% / 100% alert thresholds). Live AWS pricing must be confirmed in the AWS Pricing Calculator before long-term production commitments.

---

## 1. Mumbai (`ap-south-1`) Reference Unit Rates

| Resource | Configuration / Dimension | Illustrative `ap-south-1` Unit Rate | Source / Notes |
| :--- | :--- | :--- | :--- |
| **ECS Fargate (`ON_DEMAND`)** | `0.25 vCPU` + `0.5 GiB RAM` | `~$0.01247 / task-hour` | `$0.04048/vCPU-hr + $0.004445/GB-hr` |
| **ECS Fargate (`ON_DEMAND`)** | `0.50 vCPU` + `1.0 GiB RAM` (`prod` profile) | `~$0.02494 / task-hour` | Used when multi-variant volume justifies 2x CPU |
| **ECS Fargate (`FARGATE_SPOT`)** | `0.25 vCPU` + `0.5 GiB` burst tasks | `~$0.00374 / task-hour` | `~70%` discount vs Fargate On-Demand |
| **VPC Gateway Endpoints** | `S3` + `DynamoDB` | `$0.00 / month` | Zero hourly or per-GB endpoint fee |
| **VPC Interface Endpoints** | 4 endpoints (`ecr.api`, `ecr.dkr`, `sqs`, `logs`) x 2 AZs (`8` ENIs) | `~$0.01/ENI-hr + $0.01/GB` (~`$58.40/month`) | Enabled **only** when `networking_profile = "isolated"` |
| **NAT Gateway** | Avoided in both profiles | `$0.00 / month` | `economy` uses public subnet egress; `isolated` uses endpoints |
| **S3 Standard Storage** | Originals + Thumbnails + Site | `~$0.025 / GB-month` | Controlled via `s3_expiration_days` lifecycle rule |
| **DynamoDB (`PAY_PER_REQUEST`)** | `1 WCU` / `1 RCU` on-demand + PITR (`prod`) | `$1.25 / 1M WRU`, `$0.25 / 1M RRU` | PITR optional (`$0.20 / GB-month`) |
| **SQS Standard** | Requests (poll + send + delete) | `$0.40 / 1M requests` | `wait_time_seconds = 20` minimizes empty-receive polling |
| **AWS KMS CMK** | Optional customer-managed key (`enable_kms_cmk = true`) | `$1.00 / key-month` + `$0.03 / 10k reqs` | Bucket Keys enabled (`bucket_key_enabled = true`) |
| **CloudWatch Logs & Alarms** | Custom metric filters, logs, standard alarms, dashboard | `$0.50/GB ingested`, `$0.10/alarm`, `$3.00/dash` | `log_retention_days` bounded (`7d dev`, `30d prod`) |
| **Cognito / API GW v2 / Lambda** | HTTP API v2 + JWT Auth + Python Lambda (`256 MiB`) | `$1.00 / 1M HTTP reqs`, `$0.0000042/GB-s` | Negligible under `<100k` requests/month |

---

## 2. Three-Scenario Cost Breakdown

### Scenario 1: 4-Hour University Demonstration Window
Assumptions: `1` demonstration (`4 hours`), `~1,500` uploaded images (including 500–1,000 burst benchmark), `0.25 vCPU / 0.5 GiB` tasks scaling `1 -> 5` briefly (~`6` task-hours total), `ECONOMY` VPC, S3 + DynamoDB + SQS + CloudWatch.

| Component | `AUTO_WARM` (`ECONOMY`, On-Demand) | `AUTO_ZERO` (`MIXED_SPOT`, Economy) | Notes |
| :--- | ---: | ---: | :--- |
| ECS Fargate Compute (`~6` task-hrs burst + warm) | `~$0.08` | `~$0.04` | Burst tasks utilize `FARGATE_SPOT` where available |
| S3 + SQS + DynamoDB + Lambda/API GW | `~$0.03` | `~$0.03` | `< 50,000` API/SQS/DDB ops, `< 5 GB` temporary S3 |
| CloudWatch Dashboard + Metrics + Alarms | `~$0.15` (pro-rated day) | `~$0.15` (pro-rated day) | Destroyed or `run_worker = false` after demo |
| **Total 4-Hour Demo Cost** | **`~$0.26`** | **`~$0.22`** | Easily stays within the **`$5.00/mo` AWS Budget** |

### Scenario 2: Low-Traffic Monthly Profile (`5,000` images/month, intermittent bursts)
Assumptions: `5,000` images/month (`~2 MB` average original = `10 GB` input/month, `90-day` S3 lifecycle -> `~30 GB` steady storage), ~`40,000` API + polling calls, single active processing hours `~4 hrs/month` while queue idle `~726 hrs/month`.

| Configuration Profile | Compute (`ECS`) | Network (`VPC Endpoints`) | Storage, DB, KMS, CW & API | Estimated Monthly Total |
| :--- | ---: | ---: | ---: | ---: |
| **Economy + `AUTO_WARM` (`min=1` On-Demand)** | `$9.10` (`730` task-hrs) | `$0.00` (Gateway `$0`) | `$4.50` (`S3/CW/DDB/API`) | **`~$13.60 / month`** |
| **Economy + `AUTO_ZERO` (`min=0`, `MIXED_SPOT`)** | **`$0.03`** (`~4` task-hrs) | `$0.00` | `$4.50` | **`~$4.53 / month` (`67%` lower total; `99.6%` lower compute)** |
| **Isolated Prod + `AUTO_WARM` + KMS + PITR** | `$18.21` (`0.5 vCPU` base) | `$58.40` (`4 x 2` ENIs) | `$6.80` (includes `$1` CMK + `$30d` logs) | **`~$83.41 / month`** |
| **Isolated Prod + `AUTO_ZERO` + `MIXED_SPOT`** | `$0.06` (`~4` task-hrs) | `$58.40` | `$6.80` | **`~$65.26 / month`** |

> [!TIP]
> Under **Scenario 2**, keeping **`min_capacity = 1` warm** costs `~$9.10/month` in idle Fargate compute. Enabling **`worker_mode = "auto_zero"`** eliminates idle Fargate cost almost completely (`~$0.03/month`), trading a `~45–90s` cold-start wake delay on the first message after idle for near-zero idle spend.

### Scenario 3: Higher-Volume Monthly Profile (`100,000` images/month, Multi-Variant `150/400/800`)
Assumptions: `100,000` images/month (`200 GB` raw upload/month with `90-day` expiry = `600 GB` rolling S3 raw + `~45 GB` JPEG/WebP multi-variants = `~$16.10` S3 + lifecycle), `~140` burst task-hours (`15–20` images/s aggregate across `1..10` workers), `600k` SQS requests, `500k` DynamoDB ops.

| Configuration Profile | Compute (`ECS`) | Network / Security | Storage + DB + CW + API | Estimated Monthly Total |
| :--- | ---: | ---: | ---: | ---: |
| **Economy (`ON_DEMAND`, `0.25 vCPU`)** | `$1.75` (`140` task-hrs) + `$9.10` base (`1` warm) | `$0.00` | `$21.50` | **`~$32.35 / month`** |
| **Economy (`AUTO_ZERO` + `MIXED_SPOT`)** | `$0.75` (base 1 On-Demand + 75% Spot burst) | `$0.00` | `$21.50` | **`~$22.25 / month`** |
| **Production (`ISOLATED` + `MIXED_SPOT` + KMS + PITR)** | `$1.50` (`0.5 vCPU` Mix) | `$58.40` (`8` ENIs) + `$1.20` KMS | `$24.00` | **`~$85.10 / month`** |

---

## 3. Architectural Trade-Off Summary

1. **VPC Networking (`ECONOMY` vs. `ISOLATED`)**:
   - `networking_profile = "economy"` places tasks in public subnets with **zero NAT Gateways** and **zero paid Interface Endpoints** (`$0/mo`), blocking all inbound ports (`ingress = []`) and allowing strictly HTTPS outbound.
   - `networking_profile = "isolated"` moves tasks into zero-public-IP private subnets backed by free Gateway Endpoints (`S3`, `DynamoDB`) plus 4 AWS PrivateLink Interface Endpoints (`ecr.api`, `ecr.dkr`, `sqs`, `logs` across 2 AZs = `~$58.40/mo`), removing public internet routing completely for production compliance.
2. **Idle Baseline (`AUTO_WARM` vs. `AUTO_ZERO`)**:
   - `worker_mode = "auto"` (`min=1`) keeps upload admission immediately open (`GET /health` -> `"open"`), ensuring zero cold start during interactive demos (`$9.10/mo` baseline).
   - `worker_mode = "auto_zero"` (`min=0`) drops idle compute to `$0/hr` while keeping the SQS backlog wake-from-zero metric alarm (`IF(running == 0 AND (waiting + busy) >= 1, 1, 0)`) ready to wake task #1 automatically.
3. **Storage & Registry Hygiene**:
   - `s3_expiration_days` (e.g., `90` days in `prod`) prevents unbounded S3 object growth.
   - `ecr_retain_images` (default `15`) bounds ECR container storage footprint under `$0.30/mo`.
   - S3 Bucket Keys (`bucket_key_enabled = true`) cut KMS `GenerateDataKey` call volume by >99% when `enable_kms_cmk = true`.

---

## 4. AWS Pricing Calculator Input Summary (`PENDING_MANUAL_ACTION`)

- **`PENDING_MANUAL_ACTION`**: Open [AWS Pricing Calculator](https://calculator.aws/) and save a shareable estimate link using these exact inputs:
  - **Region**: Asia Pacific (Mumbai) `ap-south-1`
  - **Amazon ECS (Fargate)**:
    - *Dev Demo (`AUTO_ZERO`)*: `1` service, Linux/x86_64, `0.25 vCPU`, `0.5 GB` memory, `10` hrs/month (`5` tasks peak burst ~`2` hrs + demo testing).
    - *Prod Monthly (`ISOLATED` + `MIXED_SPOT`)*: `1` base task `On-Demand` (`0.5 vCPU`, `1 GB`), burst `Fargate Spot` (`3:1` weight, `~140` task-hrs/month).
  - **Amazon VPC**: `0` NAT Gateways; `4` Interface Endpoints across `2` AZs (`1` hr/month x `730` hrs x `8` ENIs) for `isolated` profile only.
  - **Amazon S3**: Standard `30 GB` (`Scenario 2`) / `645 GB` (`Scenario 3`), Lifecycle expiration enabled.
  - **Amazon DynamoDB**: On-Demand (`1.25M` WRU / `500k` RRU), `1 GB` average size, PITR enabled in `prod`.
  - **Amazon SQS / Lambda / API Gateway HTTP v2 / CloudWatch**: `40k–600k` requests, `1` Dashboard (`$3`), `10` standard Alarms (`$1`), `1–5 GB` logs ingested.
  - **AWS KMS**: `1` CMK (`enable_kms_cmk = true`), Bucket Keys enabled.
