variable "observe_demo_failures" {
  description = "Opt in only for a disposable demo DLQ. Messages are never deleted."
  type        = bool
  default     = false
  validation {
    condition     = !var.observe_demo_failures || (var.environment == "demo" && var.site_origin != "")
    error_message = "The existing dev DLQ must not be polled by the scheduled observer."
  }
}
variable "enable_dlq_reconciler" {
  description = "Automate non-destructive DLQ reconciliation and S3 forensic archival in any environment."
  type        = bool
  default     = false
}
variable "alarm_topic_arn" {
  description = "Optional pre-reviewed regional SNS notification topic with confirmed recipients."
  type        = string
  default     = ""
  validation {
    condition     = var.alarm_topic_arn == "" || startswith(var.alarm_topic_arn, "arn:aws:sns:${var.aws_region}:${var.expected_account_id}:pixelflow-${var.environment}-")
    error_message = "Select a PixelFlow topic in the same account, region and environment."
  }
}

locals {
  provision_sns = var.alarm_topic_arn == "" && (var.enable_sns_alerts || var.notification_email != "")
  alerts        = var.alarm_topic_arn != "" ? [var.alarm_topic_arn] : aws_sns_topic.alerts[*].arn
  observers     = (var.observe_demo_failures || var.enable_dlq_reconciler) && var.run_worker ? local.api : toset([])
}

resource "aws_sns_topic" "alerts" {
  count             = local.provision_sns ? 1 : 0
  name              = "${local.prefix}-alerts"
  kms_master_key_id = local.kms_key_arn
}

resource "aws_sns_topic_subscription" "email" {
  count     = local.provision_sns && var.notification_email != "" ? 1 : 0
  topic_arn = aws_sns_topic.alerts[0].arn
  protocol  = "email"
  endpoint  = var.notification_email
}

resource "aws_cloudwatch_log_group" "observer" {
  for_each          = local.observers
  name              = "/aws/lambda/${local.prefix}-observer"
  retention_in_days = var.log_retention_days
  kms_key_id        = local.kms_key_arn
}
resource "aws_iam_role" "observer" {
  for_each           = local.observers
  name               = "${local.prefix}-observer"
  assume_role_policy = aws_iam_role.api[each.key].assume_role_policy
}
resource "aws_iam_role_policy" "observe" {
  for_each = local.observers
  name     = "observe-failures"
  role     = aws_iam_role.observer[each.key].id
  policy = jsonencode({ Version = "2012-10-17", Statement = concat([
    { Effect = "Allow", Action = "sqs:ReceiveMessage", Resource = aws_sqs_queue.failed.arn },
    { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:UpdateItem"], Resource = aws_dynamodb_table.jobs.arn },
    { Effect = "Allow", Action = "s3:PutObject", Resource = "${aws_s3_bucket.images["output"].arn}/dlq-archive/*" },
    { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "${aws_cloudwatch_log_group.observer[each.key].arn}:*" }
    ], length(local.alerts) > 0 ? [{ Effect = "Allow", Action = "sns:Publish", Resource = local.alerts }] : [],
  var.enable_kms_cmk ? [{ Effect = "Allow", Action = ["kms:Decrypt", "kms:Encrypt", "kms:GenerateDataKey*"], Resource = [aws_kms_key.pixelflow[0].arn] }] : []) })
}
resource "aws_lambda_function" "observer" {
  for_each         = local.observers
  function_name    = "${local.prefix}-observer"
  role             = aws_iam_role.observer[each.key].arn
  filename         = local.api_zip
  source_code_hash = filebase64sha256(local.api_zip)
  runtime          = "python3.12"
  handler          = "backend.observer.handler"
  timeout          = 30
  memory_size      = 256
  environment {
    variables = merge({
      INPUT_BUCKET   = local.buckets.input
      OUTPUT_BUCKET  = local.buckets.output
      DYNAMODB_TABLE = aws_dynamodb_table.jobs.name
      ENVIRONMENT    = var.environment
      DLQ_URL        = aws_sqs_queue.failed.id
      ARCHIVE_BUCKET = local.buckets.output
    }, length(local.alerts) > 0 ? { ALERT_TOPIC_ARN = local.alerts[0] } : {})
  }
  depends_on = [aws_iam_role_policy.observe]
}
resource "aws_cloudwatch_event_rule" "observe" {
  for_each            = local.observers
  name                = "${local.prefix}-observe"
  schedule_expression = "rate(5 minutes)"
}
resource "aws_lambda_permission" "observe" {
  for_each      = local.observers
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.observer[each.key].function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.observe[each.key].arn
}
resource "aws_cloudwatch_event_target" "observe" {
  for_each   = local.observers
  rule       = aws_cloudwatch_event_rule.observe[each.key].name
  arn        = aws_lambda_function.observer[each.key].arn
  depends_on = [aws_lambda_permission.observe]
}
