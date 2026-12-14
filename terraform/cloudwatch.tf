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
  kms_key_id        = local.kms_key_arn
}

locals {
  namespace = "PixelFlow/${var.environment}"
  filters = {
    ImagesProcessed  = { pattern = "{ $.event = \"thumbnail_written\" }", value = "1", unit = "Count" }
    ProcessingTimeMs = { pattern = "{ ($.event = \"thumbnail_written\") && ($.processingTimeMs >= 0) }", value = "$.processingTimeMs", unit = "Milliseconds" }
    ProcessingErrors = { pattern = "{ $.event = \"record_failed\" }", value = "1", unit = "Count" }
  }
  extended_filters = {
    Retries               = { pattern = "{ ($.event = \"record_failed\") && ($.attempt > 1) }", value = "1", unit = "Count" }
    DuplicateEvents       = { pattern = "{ $.event = \"duplicate_completed\" }", value = "1", unit = "Count" }
    LeaseConflicts        = { pattern = "{ $.event = \"lease_conflict\" }", value = "1", unit = "Count" }
    LeaseRecoveries       = { pattern = "{ $.event = \"lease_recovered\" }", value = "1", unit = "Count" }
    WorkerInterruptions   = { pattern = "{ $.event = \"released_on_shutdown\" }", value = "1", unit = "Count" }
    CompressionSavedBytes = { pattern = "{ ($.event = \"thumbnail_written\") && ($.savedBytes >= 0) }", value = "$.savedBytes", unit = "Bytes" }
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

resource "aws_cloudwatch_log_metric_filter" "extended" {
  for_each       = var.run_worker && var.enable_extended_observability ? local.extended_filters : {}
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
    backlog = { metric = "ApproximateNumberOfMessagesVisible", threshold = var.alarm_thresholds.backlog, description = "${var.alarm_thresholds.backlog} or more messages waiting for a worker." }
    age     = { metric = "ApproximateAgeOfOldestMessage", threshold = var.alarm_thresholds.age_seconds, description = "The oldest eligible message waited at least ${var.alarm_thresholds.age_seconds} seconds." }
    dlq     = { metric = "ApproximateNumberOfMessagesVisible", threshold = var.alarm_thresholds.dlq, description = "Inspect the DLQ and correlate message IDs with log events." }
    errors  = { metric = "ProcessingErrors", threshold = var.alarm_thresholds.errors_per_min, description = "Elevated worker processing errors per minute." }
  }
  scale_out_by_depth = var.scaling_strategy == "queue_depth"
}

resource "aws_cloudwatch_metric_alarm" "health" {
  for_each            = var.run_worker ? local.thresholds : {}
  alarm_name          = "${local.prefix}-${each.key}"
  alarm_description   = each.value.description
  alarm_actions       = concat(local.alerts, (each.key == "backlog" && local.scale_out_by_depth) ? aws_appautoscaling_policy.out[*].arn : [])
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

# Scale out by backlog per running worker: (waiting + busy) / MAX([1, running]) >= target_backlog_per_worker
resource "aws_cloudwatch_metric_alarm" "backlog_per_worker" {
  count               = local.scaling && !local.scale_out_by_depth ? 1 : 0
  alarm_name          = "${local.prefix}-backlog-per-worker"
  alarm_description   = "SQS backlog per running task exceeded ${var.alarm_thresholds.target_backlog_per_worker}."
  alarm_actions       = concat(local.alerts, aws_appautoscaling_policy.out[*].arn)
  ok_actions          = local.alerts
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = var.alarm_thresholds.target_backlog_per_worker
  evaluation_periods  = 1
  datapoints_to_alarm = 1
  treat_missing_data  = "notBreaching"

  metric_query {
    id          = "backlog_per_worker"
    expression  = "(FILL(waiting, 0) + FILL(busy, 0)) / IF(FILL(running, 0) > 0, FILL(running, 0), 1)"
    return_data = true
  }
  metric_query {
    id          = "waiting"
    return_data = false
    metric {
      namespace   = "AWS/SQS"
      metric_name = "ApproximateNumberOfMessagesVisible"
      period      = 60
      stat        = "Maximum"
      dimensions  = { QueueName = aws_sqs_queue.jobs.name }
    }
  }
  metric_query {
    id          = "busy"
    return_data = false
    metric {
      namespace   = "AWS/SQS"
      metric_name = "ApproximateNumberOfMessagesNotVisible"
      period      = 60
      stat        = "Maximum"
      dimensions  = { QueueName = aws_sqs_queue.jobs.name }
    }
  }
  metric_query {
    id          = "running"
    return_data = false
    metric {
      namespace   = "ECS/ContainerInsights"
      metric_name = "RunningTaskCount"
      period      = 60
      stat        = "Maximum"
      dimensions  = { ClusterName = local.prefix, ServiceName = local.worker_name }
    }
  }
}

# Wake ECS from zero capacity safely without conflicting with queue-out (only triggers when running == 0).
resource "aws_cloudwatch_metric_alarm" "wake_zero" {
  count               = local.auto_zero ? 1 : 0
  alarm_name          = "${local.prefix}-wake-zero"
  alarm_description   = "Wake ECS worker service from zero when messages arrive."
  alarm_actions       = concat(local.alerts, aws_appautoscaling_policy.wake[*].arn)
  ok_actions          = local.alerts
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = 1
  evaluation_periods  = 1
  datapoints_to_alarm = 1
  treat_missing_data  = "notBreaching"

  metric_query {
    id          = "wake"
    expression  = "IF(FILL(running, 0) == 0 AND (FILL(waiting, 0) + FILL(busy, 0)) >= 1, 1, 0)"
    return_data = true
  }
  metric_query {
    id          = "waiting"
    return_data = false
    metric {
      namespace   = "AWS/SQS"
      metric_name = "ApproximateNumberOfMessagesVisible"
      period      = 60
      stat        = "Maximum"
      dimensions  = { QueueName = aws_sqs_queue.jobs.name }
    }
  }
  metric_query {
    id          = "busy"
    return_data = false
    metric {
      namespace   = "AWS/SQS"
      metric_name = "ApproximateNumberOfMessagesNotVisible"
      period      = 60
      stat        = "Maximum"
      dimensions  = { QueueName = aws_sqs_queue.jobs.name }
    }
  }
  metric_query {
    id          = "running"
    return_data = false
    metric {
      namespace   = "ECS/ContainerInsights"
      metric_name = "RunningTaskCount"
      period      = 60
      stat        = "Maximum"
      dimensions  = { ClusterName = local.prefix, ServiceName = local.worker_name }
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "idle" {
  count               = var.run_worker ? 1 : 0
  alarm_name          = "${local.prefix}-idle"
  alarm_description   = "Consecutive minutes with no waiting or in-flight work."
  alarm_actions       = concat(local.alerts, aws_appautoscaling_policy.in[*].arn)
  ok_actions          = local.alerts
  comparison_operator = "LessThanOrEqualToThreshold"
  threshold           = 0
  evaluation_periods  = var.idle_scale_in_periods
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

# Extended observability alarms (CPU, Memory, Pending-without-workers, Lambda, DynamoDB throttles)
resource "aws_cloudwatch_metric_alarm" "extended" {
  for_each = (var.run_worker && var.enable_extended_observability) ? merge(
    {
      cpu_high     = { ns = "AWS/ECS", name = "CPUUtilization", stat = "Average", threshold = var.alarm_thresholds.cpu_high_percent, eval = 2, dims = { ClusterName = local.prefix, ServiceName = local.worker_name }, desc = "Sustained high ECS CPU utilization." }
      memory_high  = { ns = "AWS/ECS", name = "MemoryUtilization", stat = "Average", threshold = var.alarm_thresholds.memory_high_percent, eval = 2, dims = { ClusterName = local.prefix, ServiceName = local.worker_name }, desc = "Sustained high ECS Memory utilization." }
      ddb_throttle = { ns = "AWS/DynamoDB", name = "ThrottledRequests", stat = "Sum", threshold = var.alarm_thresholds.dynamodb_throttles, eval = 1, dims = { TableName = aws_dynamodb_table.jobs.name }, desc = "DynamoDB request throttling detected." }
    },
    local.api_enabled ? {
      lambda_errors = { ns = "AWS/Lambda", name = "Errors", stat = "Sum", threshold = var.alarm_thresholds.lambda_errors, eval = 1, dims = { FunctionName = aws_lambda_function.api["api"].function_name }, desc = "API Lambda invocation errors detected." }
    } : {}
  ) : {}

  alarm_name          = "${local.prefix}-${replace(each.key, "_", "-")}"
  alarm_description   = each.value.desc
  alarm_actions       = local.alerts
  ok_actions          = local.alerts
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = each.value.threshold
  period              = 60
  evaluation_periods  = each.value.eval
  treat_missing_data  = "notBreaching"
  namespace           = each.value.ns
  metric_name         = each.value.name
  statistic           = each.value.stat
  dimensions          = each.value.dims
}

resource "aws_cloudwatch_metric_alarm" "pending_no_workers" {
  count               = (var.run_worker && var.enable_extended_observability) ? 1 : 0
  alarm_name          = "${local.prefix}-pending-without-workers"
  alarm_description   = "SQS messages waiting across consecutive windows while zero worker tasks run."
  alarm_actions       = local.alerts
  ok_actions          = local.alerts
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = 1
  evaluation_periods  = 3
  treat_missing_data  = "notBreaching"

  metric_query {
    id          = "stalled"
    expression  = "IF((FILL(waiting, 0) > 0) AND (FILL(running, 0) == 0), 1, 0)"
    return_data = true
  }
  metric_query {
    id          = "waiting"
    return_data = false
    metric {
      namespace   = "AWS/SQS"
      metric_name = "ApproximateNumberOfMessagesVisible"
      period      = 60
      stat        = "Maximum"
      dimensions  = { QueueName = aws_sqs_queue.jobs.name }
    }
  }
  metric_query {
    id          = "running"
    return_data = false
    metric {
      namespace   = "ECS/ContainerInsights"
      metric_name = "RunningTaskCount"
      period      = 60
      stat        = "Maximum"
      dimensions  = { ClusterName = local.prefix, ServiceName = local.worker_name }
    }
  }
}
