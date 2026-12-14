variable "aws_region" {
  description = "Region shared by both buckets and both SQS queues."
  type        = string
  default     = "ap-south-1"
}

variable "expected_account_id" {
  description = "Independently verified AWS account ID. Prevents deploying with the wrong profile."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.expected_account_id))
    error_message = "Supply the intended 12-digit AWS account ID."
  }
}

variable "environment" {
  type    = string
  default = "dev"

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{0,11}$", var.environment))
    error_message = "Use 1 to 12 lowercase letters and digits, starting with a letter."
  }
}

variable "queue" {
  description = "SQS durations in seconds. The DLQ retains messages longer than the source queue."
  type = object({
    long_poll_seconds      = optional(number, 20)
    visibility_seconds     = optional(number, 120)
    retention_seconds      = optional(number, 345600)
    dlq_retention_seconds  = optional(number, 1209600)
    max_receive_count      = optional(number, 3)
    sqs_managed_encryption = optional(bool, true)
  })
  default = {}

  validation {
    condition = (
      alltrue([for n in [var.queue.long_poll_seconds, var.queue.visibility_seconds,
        var.queue.retention_seconds, var.queue.dlq_retention_seconds, var.queue.max_receive_count
      ] : n == floor(n)]) &&
      var.queue.sqs_managed_encryption &&
      var.queue.long_poll_seconds >= 1 && var.queue.long_poll_seconds <= 20 &&
      var.queue.visibility_seconds > var.queue.long_poll_seconds && var.queue.visibility_seconds <= 43200 &&
      var.queue.retention_seconds >= 60 && var.queue.retention_seconds > var.queue.visibility_seconds &&
      var.queue.dlq_retention_seconds > var.queue.retention_seconds && var.queue.dlq_retention_seconds <= 1209600 &&
      var.queue.max_receive_count >= 1 && var.queue.max_receive_count <= 1000
    )
    error_message = "Require managed encryption, integer seconds, poll 1–20, poll < visibility <= 43200, visibility < retention (at least 60) < DLQ retention <= 1209600 and 1–1000 receives."
  }
}

variable "budget_email" {
  description = "Recipient of account-wide monthly cost alerts. Supply privately."
  type        = string
  sensitive   = true

  validation {
    condition     = can(regex("^[^@[:space:]]+@[^@[:space:]]+\\.[^@[:space:]]+$", var.budget_email))
    error_message = "Provide a valid budget notification email address."
  }
}

variable "monthly_budget_usd" {
  description = "Account-wide monthly spending alert level in US dollars."
  type        = number
  default     = 5

  validation {
    condition     = var.monthly_budget_usd > 0
    error_message = "The monthly budget must be positive."
  }
}

variable "networking_profile" {
  description = "Worker subnet placement: economy (public subnets, no NAT) or isolated (private subnets + VPC endpoints)."
  type        = string
  default     = "economy"

  validation {
    condition     = contains(["economy", "isolated"], var.networking_profile)
    error_message = "Choose economy or isolated networking_profile."
  }
}

variable "enable_gateway_endpoints" {
  description = "Attach free S3 and DynamoDB Gateway VPC endpoints (always enabled in isolated profile)."
  type        = bool
  default     = false
}

variable "enable_kms_cmk" {
  description = "Use one shared customer-managed KMS key with rotation across S3, SQS, SNS, DynamoDB, and Logs."
  type        = bool
  default     = false
}

variable "enable_dynamodb_pitr" {
  description = "Enable DynamoDB Point-in-Time Recovery (recommended for production)."
  type        = bool
  default     = false
}

variable "s3_expiration_days" {
  description = "Optional S3 object expiration in days (0 disables lifecycle deletion)."
  type        = number
  default     = 0

  validation {
    condition     = var.s3_expiration_days == 0 || (var.s3_expiration_days >= 1 && var.s3_expiration_days == floor(var.s3_expiration_days))
    error_message = "Use 0 or a positive integer number of days."
  }
}

variable "ecr_retain_images" {
  description = "Number of tagged ECR worker images to retain via lifecycle policy (0 leaves lifecycle unconfigured)."
  type        = number
  default     = 0

  validation {
    condition     = var.ecr_retain_images >= 0 && var.ecr_retain_images == floor(var.ecr_retain_images)
    error_message = "Provide a non-negative integer image count."
  }
}

variable "notification_email" {
  description = "Optional SNS email subscription endpoint (requires manual confirmation link in email after apply)."
  type        = string
  default     = ""
  sensitive   = true

  validation {
    condition     = var.notification_email == "" || can(regex("^[^@[:space:]]+@[^@[:space:]]+\\.[^@[:space:]]+$", var.notification_email))
    error_message = "Provide a valid email address or leave empty."
  }
}

variable "enable_sns_alerts" {
  description = "Provision managed SNS alert topic (auto-enabled when notification_email is set)."
  type        = bool
  default     = false
}

variable "enable_extended_observability" {
  description = "Provision additional ECS CPU/Memory, Zero-Worker, Lambda, DDB throttle alarms and detailed metric filters."
  type        = bool
  default     = false
}

variable "alarm_thresholds" {
  description = "Parameterized CloudWatch alarm and scaling thresholds."
  type = object({
    backlog                   = optional(number, 20)
    age_seconds               = optional(number, 120)
    dlq                       = optional(number, 1)
    errors_per_min            = optional(number, 2)
    cpu_high_percent          = optional(number, 85)
    memory_high_percent       = optional(number, 85)
    lambda_errors             = optional(number, 1)
    dynamodb_throttles        = optional(number, 1)
    target_backlog_per_worker = optional(number, 10)
  })
  default = {}

  validation {
    condition = (
      var.alarm_thresholds.backlog >= 1 &&
      var.alarm_thresholds.age_seconds >= 60 &&
      var.alarm_thresholds.dlq >= 1 &&
      var.alarm_thresholds.errors_per_min >= 1 &&
      var.alarm_thresholds.cpu_high_percent > 0 && var.alarm_thresholds.cpu_high_percent <= 100 &&
      var.alarm_thresholds.memory_high_percent > 0 && var.alarm_thresholds.memory_high_percent <= 100 &&
      var.alarm_thresholds.target_backlog_per_worker >= 1
    )
    error_message = "All alarm thresholds must be positive and percentages <= 100."
  }
}
