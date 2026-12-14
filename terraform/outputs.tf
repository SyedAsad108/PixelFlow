output "input_bucket" {
  value = aws_s3_bucket.images["input"].bucket
}

output "output_bucket" {
  value = aws_s3_bucket.images["output"].bucket
}

output "queue_url" {
  value = aws_sqs_queue.jobs.id
}

output "dlq_url" {
  value = aws_sqs_queue.failed.id
}

output "region" {
  value = var.aws_region
}

output "budget_name" {
  value = aws_budgets_budget.monthly.name
}

output "dynamodb_table" {
  value = aws_dynamodb_table.jobs.name
}

output "sns_alert_topic_arn" {
  value = length(local.alerts) > 0 ? local.alerts[0] : null
}

output "kms_key_arn" {
  value = local.kms_key_arn
}

output "networking_profile" {
  value = var.networking_profile
}

output "scaling_configuration" {
  value = {
    mode             = var.worker_mode
    strategy         = var.scaling_strategy
    capacity_profile = var.capacity_profile
    min_capacity     = local.minimum
    max_capacity     = local.maximum
    idle_periods     = var.idle_scale_in_periods
  }
}
