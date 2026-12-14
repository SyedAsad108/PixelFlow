# Mock-provider tests for PixelFlow 2.0 profiles: AUTO_ZERO, BACKLOG_PER_WORKER,
# ISOLATED VPC, KMS CMK, Fargate Spot, SNS/Extended Observability, Lifecycle & DLQ Reconciler.
mock_provider "aws" {}

variables {
  cursor_key          = "mock-only-key-for-terraform-test-0000"
  expected_account_id = "123456789012"
  budget_email        = "ops@example.com"
}

override_data {
  target = data.aws_availability_zones.available
  values = { names = ["ap-south-1a", "ap-south-1b"] }
}

override_data {
  target = data.aws_ecr_image.worker
  values = { image_digest = "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" }
}

override_resource {
  target = aws_ecs_cluster.worker
  values = { id = "arn:aws:ecs:ap-south-1:123456789012:cluster/pixelflow-dev", name = "pixelflow-dev" }
}

override_resource {
  target = aws_iam_role.task
  values = { arn = "arn:aws:iam::123456789012:role/pixelflow-dev-worker-task", name = "pixelflow-dev-worker-task" }
}

override_resource {
  target = aws_iam_role.execution
  values = { arn = "arn:aws:iam::123456789012:role/pixelflow-dev-worker-execution", name = "pixelflow-dev-worker-execution" }
}

override_resource {
  target = aws_ecs_task_definition.worker
  values = { arn = "arn:aws:ecs:ap-south-1:123456789012:task-definition/pixelflow-dev-worker:1" }
}

override_resource {
  target = aws_s3_bucket.images["input"]
  values = { id = "mock-input", arn = "arn:aws:s3:::mock-input", bucket = "mock-input" }
}

override_resource {
  target = aws_s3_bucket.images["output"]
  values = { id = "mock-output", arn = "arn:aws:s3:::mock-output", bucket = "mock-output" }
}

override_resource {
  target = aws_sqs_queue.jobs
  values = { id = "https://sqs.ap-south-1.amazonaws.com/123456789012/pixelflow-dev-jobs", arn = "arn:aws:sqs:ap-south-1:123456789012:pixelflow-dev-jobs", name = "pixelflow-dev-jobs" }
}

override_resource {
  target = aws_sqs_queue.failed
  values = { id = "https://sqs.ap-south-1.amazonaws.com/123456789012/pixelflow-dev-dlq", arn = "arn:aws:sqs:ap-south-1:123456789012:pixelflow-dev-dlq", name = "pixelflow-dev-dlq" }
}

override_resource {
  target = aws_cognito_user_pool.users["api"]
  values = { id = "ap-south-1_mockpool01", endpoint = "cognito-idp.ap-south-1.amazonaws.com/ap-south-1_mockpool01" }
}

override_resource {
  target = aws_iam_role.api["api"]
  values = { arn = "arn:aws:iam::123456789012:role/pixelflow-prod-api" }
}

override_resource {
  target = aws_iam_role.observer["api"]
  values = { arn = "arn:aws:iam::123456789012:role/pixelflow-prod-observer" }
}

override_resource {
  target = aws_apigatewayv2_api.images["api"]
  values = { execution_arn = "arn:aws:execute-api:ap-south-1:123456789012:mockapi" }
}

override_resource {
  target = aws_kms_key.pixelflow
  values = {
    arn    = "arn:aws:kms:ap-south-1:123456789012:key/mock-cmk-1"
    key_id = "mock-cmk-1"
  }
}

override_resource {
  target = aws_sns_topic.alerts
  values = {
    arn = "arn:aws:sns:ap-south-1:123456789012:pixelflow-dev-alerts"
  }
}

override_resource {
  target = aws_appautoscaling_policy.wake
  values = {
    arn = "arn:aws:autoscaling:ap-south-1:123456789012:scalingPolicy:wake"
  }
}

override_resource {
  target = aws_appautoscaling_policy.out
  values = {
    arn = "arn:aws:autoscaling:ap-south-1:123456789012:scalingPolicy:out"
  }
}

override_resource {
  target = aws_appautoscaling_policy.in
  values = {
    arn = "arn:aws:autoscaling:ap-south-1:123456789012:scalingPolicy:in"
  }
}

override_resource {
  target = aws_cloudwatch_event_rule.observe["api"]
  values = {
    arn = "arn:aws:events:ap-south-1:123456789012:rule/pixelflow-prod-dlq-reconciler"
  }
}

override_resource {
  target = aws_lambda_function.observer["api"]
  values = {
    arn           = "arn:aws:lambda:ap-south-1:123456789012:function:pixelflow-prod-observer"
    function_name = "pixelflow-prod-observer"
  }
}

run "auto_zero_and_backlog_per_worker" {
  variables {
    run_worker            = true
    worker_mode           = "auto_zero"
    scaling_strategy      = "backlog_per_worker"
    max_worker_capacity   = 12
    idle_scale_in_periods = 5
    alarm_thresholds = {
      target_backlog_per_worker = 15
    }
  }
  assert {
    condition = (
      aws_appautoscaling_target.worker.min_capacity == 0 &&
      aws_appautoscaling_target.worker.max_capacity == 12 &&
      length(aws_appautoscaling_policy.wake) == 1 &&
      length(aws_cloudwatch_metric_alarm.wake_zero) == 1 &&
      length(aws_cloudwatch_metric_alarm.backlog_per_worker) == 1 &&
      aws_cloudwatch_metric_alarm.backlog_per_worker[0].threshold == 15 &&
      aws_cloudwatch_metric_alarm.idle[0].evaluation_periods == 5 &&
      !contains(aws_cloudwatch_metric_alarm.health["backlog"].alarm_actions, aws_appautoscaling_policy.out[0].arn)
    )
    error_message = "AUTO_ZERO + backlog_per_worker must avoid competing controllers and wake cleanly from 0."
  }
}

run "isolated_vpc_kms_spot_sns_prod_profile" {
  command = plan
  variables {
    environment                     = "prod"
    run_worker                      = true
    worker_mode                     = "auto"
    scaling_strategy                = "backlog_per_worker"
    max_worker_capacity             = 20
    networking_profile              = "isolated"
    enable_kms_cmk                  = true
    enable_dynamodb_pitr            = true
    capacity_profile                = "mixed_spot"
    worker_cpu                      = 512
    worker_memory                   = 1024
    log_retention_days              = 30
    s3_expiration_days              = 90
    ecr_retain_images               = 15
    notification_email              = "alerts@example.com"
    enable_extended_observability   = true
    enable_dlq_reconciler           = true
    demo_disable_daily_upload_quota = false
    site_origin                     = "https://d123456abcdef.cloudfront.net"
    cursor_key                      = "mock-only-key-for-terraform-test-0000"
  }
  assert {
    condition = (
      length(aws_subnet.private) == 2 &&
      length(aws_vpc_endpoint.gateway) == 2 &&
      length(aws_vpc_endpoint.interface) == 5 &&
      one(aws_ecs_service.worker.network_configuration).assign_public_ip == false &&
      length(aws_ecs_cluster_capacity_providers.worker) == 1 &&
      length(aws_ecs_service.worker.capacity_provider_strategy) == 2 &&
      contains([for s in aws_ecs_service.worker.capacity_provider_strategy : s.capacity_provider], "FARGATE_SPOT") &&
      aws_kms_key.pixelflow[0].enable_key_rotation == true &&
      one(aws_dynamodb_table.jobs.point_in_time_recovery).enabled == true &&
      length(aws_s3_bucket_lifecycle_configuration.images) == 2 &&
      length(aws_ecr_lifecycle_policy.worker) == 1 &&
      length(aws_sns_topic.alerts) == 1 &&
      length(aws_sns_topic_subscription.email) == 1 &&
      length(aws_cloudwatch_log_metric_filter.extended) == 6 &&
      length(aws_cloudwatch_metric_alarm.extended) == 4 &&
      length(aws_cloudwatch_metric_alarm.pending_no_workers) == 1 &&
      length(aws_lambda_function.observer) == 1 &&
      aws_lambda_function.api["api"].environment[0].variables.DAILY_UPLOAD_LIMIT == "100"
    )
    error_message = "Production isolated profile must enforce KMS, private endpoints, Spot mix, SNS, extended alarms, lifecycle & reconciler."
  }
}

run "reject_invalid_networking_and_capacity" {
  command = plan
  variables {
    networking_profile = "public_wide_open"
  }
  expect_failures = [var.networking_profile]
}

run "reject_invalid_spot_weight" {
  command = plan
  variables {
    capacity_profile = "mixed_spot"
    spot_strategy    = { on_demand_base = 1, on_demand_weight = 1, spot_weight = 0 }
  }
  expect_failures = [var.spot_strategy]
}
