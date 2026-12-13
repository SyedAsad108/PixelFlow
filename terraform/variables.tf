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
