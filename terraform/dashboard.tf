locals {
  jobs               = ["QueueName", aws_sqs_queue.jobs.name]
  service_dimensions = ["ClusterName", local.prefix, "ServiceName", local.worker_name]
  charts = [
    { title = "Main queue · messages", stat = "Maximum", metrics = [
      concat(["AWS/SQS", "ApproximateNumberOfMessagesVisible"], local.jobs, [{ label = "Waiting" }]),
      concat(["AWS/SQS", "ApproximateNumberOfMessagesNotVisible"], local.jobs, [{ label = "In flight" }])
    ] },
    { title = "Oldest eligible message · seconds", stat = "Maximum", metrics = [
      concat(["AWS/SQS", "ApproximateAgeOfOldestMessage"], local.jobs)
    ] },
    { title = "Dead-letter queue · visible", stat = "Maximum", metrics = [
      ["AWS/SQS", "ApproximateNumberOfMessagesVisible", "QueueName", aws_sqs_queue.failed.name, { label = "Awaiting review", color = "#b63742" }]
    ] },
    { title = "Queue activity · per minute", stat = "Sum", metrics = [
      for verb in ["Sent", "Received", "Deleted"] : concat(["AWS/SQS", "NumberOfMessages${verb}"], local.jobs, [{ label = verb }])
    ] },
    { title = "Fargate service · percent", stat = "Average", metrics = [
      for name in ["CPUUtilization", "MemoryUtilization"] : concat(["AWS/ECS", name], local.service_dimensions)
    ] },
    { title = "Worker tasks · Container Insights", stat = "Maximum", metrics = [
      for name in ["DesiredTaskCount", "RunningTaskCount"] : concat(["ECS/ContainerInsights", name], local.service_dimensions)
    ] },
    { title = "Completed images · per minute", stat = "Sum", metrics = [[local.namespace, "ImagesProcessed"]] },
    { title = "Image conversion · milliseconds", stat = "Average", metrics = [
      [local.namespace, "ProcessingTimeMs", { label = "Mean" }],
      [local.namespace, "ProcessingTimeMs", { stat = "p95", label = "P95" }]
    ] },
    { title = "Failed attempts · per minute", stat = "Sum", metrics = [[local.namespace, "ProcessingErrors", { color = "#b63742" }]] }
  ]
  extended_charts_json = var.enable_extended_observability ? jsonencode([
    { title = "Retries & duplicates · per minute", stat = "Sum", metrics = [
      [local.namespace, "Retries", { label = "Retries" }],
      [local.namespace, "DuplicateEvents", { label = "Duplicates" }]
    ] },
    { title = "Lease recoveries & interruptions", stat = "Sum", metrics = [
      [local.namespace, "LeaseRecoveries", { label = "Recoveries" }],
      [local.namespace, "LeaseConflicts", { label = "Conflicts" }],
      [local.namespace, "WorkerInterruptions", { label = "Interruptions" }]
    ] },
    { title = "Compression savings · bytes", stat = "Sum", metrics = [[local.namespace, "CompressionSavedBytes"]] }
  ]) : "[]"
  all_charts = concat(local.charts, jsondecode(local.extended_charts_json))
}

resource "aws_cloudwatch_dashboard" "monitor" {
  count          = var.run_worker ? 1 : 0
  dashboard_name = local.prefix
  dashboard_body = jsonencode({
    start          = "-PT1H"
    periodOverride = "inherit"
    widgets = concat([
      { type = "text", x = 0, y = 0, width = 24, height = 2, properties = {
        markdown = "# PixelFlow · ${var.environment} / ${var.aws_region}\nMode: ${var.worker_mode} (${var.scaling_strategy}, ${var.capacity_profile}, ${var.networking_profile}). Task bounds: ${local.minimum}–${local.maximum}. One-minute windows."
      } },
      { type = "alarm", x = 0, y = 2, width = 24, height = 3, properties = {
        title = "Service health", alarms = concat([for a in aws_cloudwatch_metric_alarm.health : a.arn], aws_cloudwatch_metric_alarm.idle[*].arn, aws_cloudwatch_metric_alarm.backlog_per_worker[*].arn, aws_cloudwatch_metric_alarm.wake_zero[*].arn, [for a in aws_cloudwatch_metric_alarm.extended : a.arn], aws_cloudwatch_metric_alarm.pending_no_workers[*].arn)
      } }
      ], [for i, chart in local.all_charts : {
        type = "metric", x = 8 * (i % 3), y = 5 + 6 * floor(i / 3), width = 8, height = 6
        properties = merge(chart, {
          view  = "timeSeries", region = var.aws_region, period = 60, stacked = false,
          yAxis = { left = { min = 0 } }
        })
    }])
  })
}
