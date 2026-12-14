variable "log_retention_days" {
  type        = number
  default     = 3
  description = "Retention of worker and Container Insights performance logs."
  validation {
    condition     = contains([1, 3, 5, 7, 14, 30], var.log_retention_days)
    error_message = "Select 1, 3, 5, 7, 14 or 30 days."
  }
}

resource "aws_cloudwatch_log_group" "performance" {
  name              = "/aws/ecs/containerinsights/${local.prefix}/performance"
  retention_in_days = var.log_retention_days
}

locals {
  namespace = "PixelFlow/${var.environment}"
  filters = {
    ImagesProcessed  = { pattern = "{ $.event = \"thumbnail_written\" }", value = "1", unit = "Count" }
    ProcessingTimeMs = { pattern = "{ ($.event = \"thumbnail_written\") && ($.processingTimeMs >= 0) }", value = "$.processingTimeMs", unit = "Milliseconds" }
    ProcessingErrors = { pattern = "{ $.event = \"record_failed\" }", value = "1", unit = "Count" }
  }
  queries = {
    failures   = <<-QUERY
      fields @timestamp, batchId, imageId, workerId, attempt, stage, error
      | filter event = "record_failed"
      | sort @timestamp desc
      | limit 100
    QUERY
    image      = <<-QUERY
      fields @timestamp, event, batchId, workerId, attempt, processingTimeMs, error, messageId
      | filter imageId = "REPLACE_IMAGE_ID"
      | sort @timestamp asc
    QUERY
    latency    = <<-QUERY
      filter event = "thumbnail_written"
      | stats avg(processingTimeMs) as avgMs, pct(processingTimeMs, 95) as p95Ms, count(*) as processed by batchId
    QUERY
    workers    = <<-QUERY
      filter event = "thumbnail_written"
      | stats count(*) as processed, avg(processingTimeMs) as avgMs, pct(processingTimeMs, 95) as p95Ms by batchId, workerId
      | sort processed desc
    QUERY
    activity   = <<-QUERY
      filter event = "thumbnail_written"
      | stats count(*) as imagesPerMinute by bin(1m), workerId
    QUERY
    retries    = <<-QUERY
      filter event = "record_failed" or (event = "thumbnail_written" and attempt > 1)
      | stats count(*) as events, max(attempt) as lastAttempt by batchId, imageId, workerId, event, error
    QUERY
    throughput = <<-QUERY
      filter event = "thumbnail_written"
      | stats count(*) as imagesPerMinute by bin(1m), batchId
    QUERY
  }
}

# Leave IDs in logs. A metric series per image would be expensive.
resource "aws_cloudwatch_log_metric_filter" "worker" {
  for_each       = var.run_worker ? local.filters : {}
  name           = "${local.prefix}-${each.key}"
  log_group_name = aws_cloudwatch_log_group.worker.name
  pattern        = each.value.pattern
  metric_transformation {
    name      = each.key
    namespace = local.namespace
    value     = each.value.value
    unit      = each.value.unit
  }
}

resource "aws_cloudwatch_query_definition" "worker" {
  for_each        = local.queries
  name            = "${local.prefix}/${each.key}"
  log_group_names = [aws_cloudwatch_log_group.worker.name]
  query_string    = trimspace(each.value)
}

locals {
  thresholds = {
    backlog = { metric = "ApproximateNumberOfMessagesVisible", threshold = 20, description = "20 or more messages waiting for a worker." }
    age     = { metric = "ApproximateAgeOfOldestMessage", threshold = 120, description = "The oldest eligible message waited two minutes." }
    dlq     = { metric = "ApproximateNumberOfMessagesVisible", threshold = 1, description = "Inspect the DLQ and correlate message IDs with log events." }
    errors  = { metric = "ProcessingErrors", threshold = 2, description = "Two or more processing attempts failed in one minute." }
  }
}

resource "aws_cloudwatch_metric_alarm" "health" {
  for_each            = var.run_worker ? local.thresholds : {}
  alarm_name          = "${local.prefix}-${each.key}"
  alarm_description   = each.value.description
  alarm_actions       = concat(local.alerts, each.key == "backlog" ? aws_appautoscaling_policy.out[*].arn : [])
  ok_actions          = local.alerts
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = each.value.threshold
  period              = 60
  evaluation_periods  = 1
  datapoints_to_alarm = each.key == "backlog" ? 1 : null
  treat_missing_data  = "notBreaching"
  namespace           = each.key == "errors" ? local.namespace : "AWS/SQS"
  metric_name         = each.value.metric
  statistic           = each.key == "errors" ? "Sum" : "Maximum"
  dimensions = each.key == "errors" ? {} : {
    QueueName = each.key == "dlq" ? aws_sqs_queue.failed.name : aws_sqs_queue.jobs.name
  }
}

resource "aws_cloudwatch_metric_alarm" "idle" {
  count               = var.run_worker ? 1 : 0
  alarm_name          = "${local.prefix}-idle"
  alarm_description   = "Three consecutive minutes with no waiting or in-flight work."
  alarm_actions       = concat(local.alerts, aws_appautoscaling_policy.in[*].arn)
  ok_actions          = local.alerts
  comparison_operator = "LessThanOrEqualToThreshold"
  threshold           = 0
  evaluation_periods  = 3
  treat_missing_data  = "notBreaching"
  metric_query {
    id = "total"
    # Drop incomplete minutes. A late sample must not mask every idle window.
    expression  = "IF((FILL(waiting,-1) >= 0) AND (FILL(busy,-1) >= 0), waiting + busy)"
    return_data = true
  }
  dynamic "metric_query" {
    for_each = { waiting = "ApproximateNumberOfMessagesVisible", busy = "ApproximateNumberOfMessagesNotVisible" }
    content {
      id          = metric_query.key
      return_data = false
      metric {
        namespace   = "AWS/SQS"
        metric_name = metric_query.value
        period      = 60
        stat        = "Maximum"
        dimensions  = { QueueName = aws_sqs_queue.jobs.name }
      }
    }
  }
}
