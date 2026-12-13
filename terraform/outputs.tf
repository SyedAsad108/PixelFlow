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
