resource "aws_sqs_queue" "failed" {
  name                      = "${local.prefix}-dlq"
  message_retention_seconds = var.queue.dlq_retention_seconds
  sqs_managed_sse_enabled   = var.enable_kms_cmk ? null : var.queue.sqs_managed_encryption
  kms_master_key_id         = local.kms_key_arn
}

resource "aws_sqs_queue" "jobs" {
  name                       = "${local.prefix}-jobs"
  fifo_queue                 = false
  receive_wait_time_seconds  = var.queue.long_poll_seconds
  visibility_timeout_seconds = var.queue.visibility_seconds
  message_retention_seconds  = var.queue.retention_seconds
  sqs_managed_sse_enabled    = var.enable_kms_cmk ? null : var.queue.sqs_managed_encryption
  kms_master_key_id          = local.kms_key_arn

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.failed.arn
    maxReceiveCount     = var.queue.max_receive_count
  })
}

resource "aws_sqs_queue_redrive_allow_policy" "failed" {
  queue_url = aws_sqs_queue.failed.id
  redrive_allow_policy = jsonencode({
    redrivePermission = "byQueue"
    sourceQueueArns   = [aws_sqs_queue.jobs.arn]
  })
}

resource "aws_sqs_queue_policy" "uploads" {
  queue_url = aws_sqs_queue.jobs.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AllowInputBucketOnly"
      Effect    = "Allow"
      Principal = { Service = "s3.amazonaws.com" }
      Action    = "sqs:SendMessage"
      Resource  = aws_sqs_queue.jobs.arn
      Condition = {
        ArnEquals    = { "aws:SourceArn" = aws_s3_bucket.images["input"].arn }
        StringEquals = { "aws:SourceAccount" = var.expected_account_id }
      }
    }, local.queue_tls["jobs"]]
  })
}

locals {
  queue_tls = { for k, queue in { jobs = aws_sqs_queue.jobs, failed = aws_sqs_queue.failed } : k => {
    Sid       = "DenyInsecureTransport"
    Effect    = "Deny"
    Principal = "*"
    Action    = "sqs:*"
    Resource  = queue.arn
    Condition = { Bool = { "aws:SecureTransport" = "false", "aws:PrincipalIsAWSService" = "false" } }
  } }
}

resource "aws_sqs_queue_policy" "failed_tls" {
  queue_url = aws_sqs_queue.failed.id
  policy    = jsonencode({ Version = "2012-10-17", Statement = [local.queue_tls["failed"]] })
}
