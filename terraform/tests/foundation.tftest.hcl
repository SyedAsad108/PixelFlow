# Terraform's mock provider simulates resources in test-only state. No AWS calls.
mock_provider "aws" {}

override_resource {
  target = aws_appautoscaling_policy.out
  values = { arn = "arn:aws:autoscaling:ap-south-1:123456789012:scalingPolicy:out" }
}

override_resource {
  target = aws_appautoscaling_policy.in
  values = { arn = "arn:aws:autoscaling:ap-south-1:123456789012:scalingPolicy:in" }
}

run "automatic_capacity" {
  variables {
    run_worker  = true
    worker_mode = "auto"
  }
  assert {
    condition = (
      aws_appautoscaling_target.worker.resource_id == "service/pixelflow-dev/pixelflow-dev-worker" &&
      aws_appautoscaling_target.worker.min_capacity == 1 &&
      aws_appautoscaling_target.worker.max_capacity == 5 &&
      aws_cloudwatch_metric_alarm.health["backlog"].metric_name == "ApproximateNumberOfMessagesVisible" &&
      aws_cloudwatch_metric_alarm.health["backlog"].threshold == 20 &&
      aws_cloudwatch_metric_alarm.health["backlog"].period == 60 &&
      aws_cloudwatch_metric_alarm.health["backlog"].evaluation_periods == 1 &&
      aws_cloudwatch_metric_alarm.health["backlog"].datapoints_to_alarm == 1 &&
      one(aws_cloudwatch_metric_alarm.health["backlog"].alarm_actions) == aws_appautoscaling_policy.out[0].arn &&
      one(aws_cloudwatch_metric_alarm.idle[0].alarm_actions) == aws_appautoscaling_policy.in[0].arn &&
      one(aws_appautoscaling_policy.out[0].step_scaling_policy_configuration).cooldown == 30 &&
      one(one(aws_appautoscaling_policy.in[0].step_scaling_policy_configuration).step_adjustment).scaling_adjustment == -1 &&
      alltrue([for depth, adjustment in { "20" = 1, "99" = 1, "100" = 2, "299" = 2, "300" = 4, "2000" = 4 } :
        [for s in one(aws_appautoscaling_policy.out[0].step_scaling_policy_configuration).step_adjustment :
          s.scaling_adjustment if tonumber(depth) - 20 >= tonumber(s.metric_interval_lower_bound) &&
          tonumber(depth) - 20 < tonumber(coalesce(s.metric_interval_upper_bound, "1000000"))
        ] == [adjustment]
      ])
    )
    error_message = "Verify queue thresholds, policy direction and capacity."
  }
}

run "fixed_five" {
  variables {
    run_worker  = true
    worker_mode = "five"
  }
  assert {
    condition = (
      aws_appautoscaling_target.worker.min_capacity == 5 &&
      aws_appautoscaling_target.worker.max_capacity == 5 &&
      length(aws_appautoscaling_policy.out) + length(aws_appautoscaling_policy.in) == 0 &&
      length(aws_cloudwatch_metric_alarm.health["backlog"].alarm_actions) == 0 &&
      length(aws_cloudwatch_metric_alarm.idle[0].alarm_actions) == 0 &&
      local.worker_environment.DEMO_PROCESSING_DELAY == "0"
    )
    error_message = "A fixed benchmark needs five workers without policies or delay."
  }
}

run "reject_unknown_worker_mode" {
  command = plan
  variables { worker_mode = "unlimited" }
  expect_failures = [var.worker_mode]
}

run "idle_monitoring" {
  assert {
    condition = (
      one(aws_ecs_cluster.worker.setting).value == "disabled" &&
      aws_appautoscaling_target.worker.min_capacity == 0 &&
      aws_appautoscaling_target.worker.max_capacity == 0 &&
      length(aws_cloudwatch_log_metric_filter.worker) == 0 &&
      length(aws_cloudwatch_metric_alarm.health) == 0 &&
      length(aws_cloudwatch_metric_alarm.idle) == 0 &&
      length(aws_cloudwatch_dashboard.monitor) == 0 &&
      length(aws_cloudwatch_query_definition.worker) == 7
    )
    error_message = "Idle deployments should retain queries without alarms, dashboard, filters or Container Insights."
  }
}

run "monitoring" {
  variables {
    run_worker = true
  }
  assert {
    condition = (
      length(aws_cloudwatch_log_metric_filter.worker) == 3 &&
      aws_cloudwatch_log_metric_filter.worker["ProcessingTimeMs"].metric_transformation[0].value == "$.processingTimeMs" &&
      length(aws_cloudwatch_query_definition.worker) == 7 &&
      length(jsondecode(aws_cloudwatch_dashboard.monitor[0].dashboard_body).widgets) == 11 &&
      length(aws_cloudwatch_metric_alarm.health) == 4 &&
      aws_cloudwatch_metric_alarm.health["dlq"].dimensions.QueueName == aws_sqs_queue.failed.name &&
      length(aws_cloudwatch_metric_alarm.idle[0].metric_query) == 3 &&
      aws_cloudwatch_metric_alarm.idle[0].evaluation_periods == 3
    )
    error_message = "Review dashboard, queries, metrics, alarm coverage and idle monitoring cost."
  }
}

run "supervised_monitoring" {
  variables {
    run_worker         = true
    log_retention_days = 5
  }
  assert {
    condition = (
      one(aws_ecs_cluster.worker.setting).value == "enabled" &&
      aws_cloudwatch_log_group.worker.retention_in_days == 5 &&
      aws_cloudwatch_log_group.performance.retention_in_days == 5
    )
    error_message = "Supervised demo needs task counts and bounded log retention."
  }
}

run "reject_unlimited_logs" {
  command = plan
  variables {
    log_retention_days = 0
  }
  expect_failures = [var.log_retention_days]
}

override_resource {
  target = aws_iam_role.task
  values = { arn = "arn:aws:iam::123456789012:role/pixelflow-dev-worker-task" }
}

override_resource {
  target = aws_iam_role.execution
  values = { arn = "arn:aws:iam::123456789012:role/pixelflow-dev-worker-execution" }
}

override_resource {
  target = aws_ecs_cluster.worker
  values = { id = "arn:aws:ecs:ap-south-1:123456789012:cluster/pixelflow-dev" }
}

override_resource {
  target = aws_ecs_task_definition.worker
  values = { arn = "arn:aws:ecs:ap-south-1:123456789012:task-definition/pixelflow-dev-worker:1" }
}

override_data {
  target = data.aws_availability_zones.available
  values = { names = ["ap-south-1a", "ap-south-1b"] }
}

override_data {
  target = data.aws_ecr_image.worker
  values = { image_digest = "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" }
}

variables {
  cursor_key          = "mock-only-key-for-terraform-test-0000"
  expected_account_id = "123456789012"
  budget_email        = "tests@example.invalid"
}

override_resource {
  target = aws_s3_bucket.images["input"]
  values = { id = "mock-input", arn = "arn:aws:s3:::mock-input" }
}

override_resource {
  target = aws_s3_bucket.images["output"]
  values = { id = "mock-output", arn = "arn:aws:s3:::mock-output" }
}

override_resource {
  target = aws_sqs_queue.jobs
  values = { arn = "arn:aws:sqs:ap-south-1:123456789012:pixelflow-dev-jobs" }
}

override_resource {
  target = aws_sqs_queue.failed
  values = { arn = "arn:aws:sqs:ap-south-1:123456789012:pixelflow-dev-dlq" }
}

run "secure_worker" {
  assert {
    condition = (
      aws_ecr_repository.worker.image_tag_mutability == "IMMUTABLE" &&
      aws_ecr_repository.worker.image_scanning_configuration[0].scan_on_push &&
      aws_appautoscaling_target.worker.max_capacity == 0 &&
      aws_ecs_service.worker.launch_type == "FARGATE" &&
      aws_ecs_service.worker.deployment_circuit_breaker[0].rollback &&
      length(aws_security_group.worker.ingress) == 0 &&
      one(aws_security_group.worker.egress).from_port == 443 &&
      one(aws_security_group.worker.egress).to_port == 443 &&
      length(distinct(aws_subnet.public[*].availability_zone)) == 2 &&
      aws_ecs_task_definition.worker.cpu == "256" &&
      aws_ecs_task_definition.worker.memory == "512" &&
      aws_iam_role.task.name != aws_iam_role.execution.name &&
      aws_cloudwatch_log_group.worker.retention_in_days == 3 &&
      jsondecode(aws_ecs_task_definition.worker.container_definitions)[0].readonlyRootFilesystem &&
      endswith(local.worker_image, "@${data.aws_ecr_image.worker.image_digest}")
    )
    error_message = "Require a private, digest-pinned non-listening worker and an idle default."
  }
}

run "single_task_demo" {
  variables { run_worker = true }
  assert {
    condition = (
      aws_appautoscaling_target.worker.min_capacity == 1 &&
      aws_appautoscaling_target.worker.max_capacity == 1 &&
      aws_ecs_service.worker.network_configuration[0].assign_public_ip &&
      jsondecode(aws_ecs_task_definition.worker.container_definitions)[0].user == "10001:10001" &&
      length(setintersection(toset(keys(local.worker_environment)), toset(["AWS_SECRET_ACCESS_KEY", "AWS_ACCESS_KEY_ID", "AWS_SESSION_TOKEN"]))) == 0 &&
      alltrue([for statement in jsondecode(aws_iam_role_policy.task.policy).Statement : statement.Resource != "*"])
    )
    error_message = "Expected a single non-root worker using the scoped task role."
  }
}

run "job_metadata" {
  assert {
    condition = (
      output.dynamodb_table == "pixelflow-dev-jobs" &&
      aws_dynamodb_table.jobs.billing_mode == "PAY_PER_REQUEST" &&
      aws_dynamodb_table.jobs.hash_key == "imageId" &&
      one(aws_dynamodb_table.jobs.global_secondary_index).name == "batchId-index" &&
      one(aws_dynamodb_table.jobs.global_secondary_index).projection_type == "ALL" &&
      one(one(aws_dynamodb_table.jobs.global_secondary_index).key_schema).attribute_name == "batchId" &&
      one(one(aws_dynamodb_table.jobs.global_secondary_index).key_schema).key_type == "HASH"
    )
    error_message = "Require the on-demand image table and its batch query index."
  }
}

run "private_storage" {
  assert {
    condition = (
      output.input_bucket != output.output_bucket &&
      length(aws_s3_bucket.images) == 2 &&
      alltrue([for k, b in aws_s3_bucket.images :
        !b.force_destroy &&
        aws_s3_bucket_public_access_block.images[k].block_public_acls &&
        aws_s3_bucket_public_access_block.images[k].ignore_public_acls &&
        aws_s3_bucket_public_access_block.images[k].block_public_policy &&
        aws_s3_bucket_public_access_block.images[k].restrict_public_buckets &&
        aws_s3_bucket_ownership_controls.images[k].rule[0].object_ownership == "BucketOwnerEnforced" &&
        one(one(aws_s3_bucket_server_side_encryption_configuration.images[k].rule).apply_server_side_encryption_by_default).sse_algorithm == "AES256" &&
        jsondecode(aws_s3_bucket_policy.https[k].policy).Statement[0].Condition.Bool["aws:SecureTransport"] == "false" &&
        jsondecode(aws_s3_bucket_policy.https[k].policy).Statement[0].Effect == "Deny"
      ])
    )
    error_message = "Both buckets require public access blocks, ownership controls, encryption and TLS."
  }
}

run "source_scoped_delivery" {
  assert {
    condition = (
      aws_s3_bucket_notification.uploads.bucket == "mock-input" &&
      one(aws_s3_bucket_notification.uploads.queue).queue_arn == aws_sqs_queue.jobs.arn &&
      one(one(aws_s3_bucket_notification.uploads.queue).events) == "s3:ObjectCreated:*" &&
      length(jsondecode(aws_sqs_queue_policy.uploads.policy).Statement) == 2 &&
      jsondecode(aws_sqs_queue_policy.uploads.policy).Statement[1].Condition.Bool["aws:SecureTransport"] == "false" &&
      jsondecode(aws_sqs_queue_policy.failed_tls.policy).Statement[0].Effect == "Deny" &&
      local.worker_environment.MAX_IMAGE_BYTES == "26214400" &&
      local.worker_environment.MAX_IMAGE_PIXELS == "16000000" &&
      jsondecode(aws_sqs_queue_policy.uploads.policy).Statement[0].Principal.Service == "s3.amazonaws.com" &&
      jsondecode(aws_sqs_queue_policy.uploads.policy).Statement[0].Action == "sqs:SendMessage" &&
      jsondecode(aws_sqs_queue_policy.uploads.policy).Statement[0].Resource == aws_sqs_queue.jobs.arn &&
      jsondecode(aws_sqs_queue_policy.uploads.policy).Statement[0].Condition.ArnEquals["aws:SourceArn"] == "arn:aws:s3:::mock-input" &&
      jsondecode(aws_sqs_queue_policy.uploads.policy).Statement[0].Condition.StringEquals["aws:SourceAccount"] == var.expected_account_id
    )
    error_message = "Allow only the intended S3 source and account to publish object creation events."
  }
}

run "retry_and_isolation" {
  assert {
    condition = (
      !aws_sqs_queue.jobs.fifo_queue &&
      aws_sqs_queue.jobs.sqs_managed_sse_enabled && aws_sqs_queue.failed.sqs_managed_sse_enabled &&
      aws_sqs_queue.jobs.visibility_timeout_seconds == 120 &&
      aws_sqs_queue.jobs.receive_wait_time_seconds == 20 &&
      aws_sqs_queue.jobs.message_retention_seconds == 345600 &&
      aws_sqs_queue.failed.message_retention_seconds == 1209600 &&
      jsondecode(aws_sqs_queue.jobs.redrive_policy).maxReceiveCount == 3 &&
      jsondecode(aws_sqs_queue.jobs.redrive_policy).deadLetterTargetArn == aws_sqs_queue.failed.arn &&
      jsondecode(aws_sqs_queue_redrive_allow_policy.failed.redrive_allow_policy).redrivePermission == "byQueue" &&
      one(jsondecode(aws_sqs_queue_redrive_allow_policy.failed.redrive_allow_policy).sourceQueueArns) == aws_sqs_queue.jobs.arn
    )
    error_message = "SQS visibility, polling, retention, encryption or redrive changed."
  }
}

run "budget_alerts" {
  assert {
    condition = (
      aws_budgets_budget.monthly.limit_amount == "5" &&
      aws_budgets_budget.monthly.time_unit == "MONTHLY" &&
      toset([for n in aws_budgets_budget.monthly.notification : n.threshold]) == toset([80, 100]) &&
      alltrue([for n in aws_budgets_budget.monthly.notification :
      n.notification_type == "ACTUAL" && one(n.subscriber_email_addresses) == var.budget_email])
    )
    error_message = "Expected monthly actual spending alerts at 80% and 100%."
  }
}

run "reject_short_dlq_retention" {
  command = plan
  variables {
    queue = { dlq_retention_seconds = 345600 }
  }
  expect_failures = [var.queue]
}

run "reject_invalid_identity" {
  command = plan
  variables {
    expected_account_id = "unverified"
  }
  expect_failures = [var.expected_account_id]
}

run "reject_missing_budget_details" {
  command = plan
  variables {
    budget_email       = ""
    monthly_budget_usd = 0
  }
  expect_failures = [var.budget_email, var.monthly_budget_usd]
}

run "reject_unencrypted_queues" {
  command = plan
  variables { queue = { sqs_managed_encryption = false } }
  expect_failures = [var.queue]
}

run "no_development_observer" {
  command = plan
  variables { observe_demo_failures = true }
  expect_failures = [var.observe_demo_failures]
}

run "isolated_demo" {
  command = plan
  variables {
    environment           = "demo"
    run_worker            = true
    enable_liveness       = true
    worker_image_tag      = "phase8-mock"
    observe_demo_failures = true
    site_origin           = "https://example.cloudfront.net"
    alarm_topic_arn       = "arn:aws:sns:ap-south-1:123456789012:pixelflow-demo-alerts"
  }
  assert {
    condition = (
      length(aws_lambda_function.observer) == 1 &&
      one(aws_cloudwatch_metric_alarm.health["errors"].ok_actions) == var.alarm_topic_arn &&
      one(aws_cloudwatch_metric_alarm.health["errors"].alarm_actions) == var.alarm_topic_arn &&
      local.worker_environment.ENABLE_LIVENESS == "true"
    )
    error_message = "Require supervised observation, liveness and recovery alerts."
  }
}

run "reject_wildcard_origin" {
  command = plan
  variables {
    site_origin = "*"
    cursor_key  = "mock-only-key-for-terraform-test-0000"
  }
  expect_failures = [var.site_origin]
}

run "api_opt_in" {
  command = plan
  variables {
    site_origin = "https://example.cloudfront.net"
    cursor_key  = "mock-only-key-for-terraform-test-0000"
  }
  assert {
    condition = (
      length(aws_apigatewayv2_route.images) == 13 &&
      alltrue([for route in aws_apigatewayv2_route.images : route.authorization_type == "JWT"]) &&
      one(aws_apigatewayv2_route.images["GET /metrics"].authorization_scopes) == "pixelflow/metrics" &&
      one(aws_cognito_user_pool.users["api"].admin_create_user_config).allow_admin_create_user_only &&
      !aws_cognito_user_pool_client.browser["api"].generate_secret &&
      length(aws_dynamodb_table.jobs.global_secondary_index) == 2 &&
      one(one(aws_s3_bucket_cors_configuration.browser["input"].cors_rule).allowed_origins) == var.site_origin &&
      one(one(aws_s3_bucket_cors_configuration.browser["output"].cors_rule).allowed_methods) == "GET" &&
      aws_lambda_function.api["api"].environment[0].variables.DAILY_UPLOAD_LIMIT == "0" &&
      aws_cognito_user_pool_client.browser["api"].access_token_validity == 60 &&
      aws_cognito_user_pool_client.browser["api"].id_token_validity == 60 &&
      aws_cognito_user_pool_client.browser["api"].refresh_token_validity == 2 &&
      aws_cognito_user_pool_client.browser["api"].enable_token_revocation &&
      one(aws_apigatewayv2_stage.default["api"].default_route_settings).throttling_rate_limit == 50 &&
      one(aws_apigatewayv2_stage.default["api"].default_route_settings).throttling_burst_limit == 100
    )
    error_message = "Require restricted identity, 24h+ refreshable tokens, ten scoped routes, burst throttling, narrow CORS and demo quota disabled."
  }
}

run "api_monitoring_iam" {
  variables {
    site_origin = "https://example.cloudfront.net"
    cursor_key  = "mock-only-key-for-terraform-test-0000"
  }
  override_resource {
    target = aws_cognito_user_pool.users["api"]
    values = {
      id = "ap-south-1_mockpool01"
    }
  }
  override_resource {
    target = aws_iam_role.api["api"]
    values = {
      arn = "arn:aws:iam::123456789012:role/pixelflow-dev-api"
    }
  }
  override_resource {
    target = aws_apigatewayv2_api.images["api"]
    values = {
      execution_arn = "arn:aws:execute-api:ap-south-1:123456789012:mockapi"
    }
  }
  assert {
    condition = (
      contains(flatten([for s in jsondecode(aws_iam_role_policy.api["api"].policy).Statement : try(tolist(s.Action), [s.Action])]), "application-autoscaling:DescribeScalableTargets") &&
      contains(flatten([for s in jsondecode(aws_iam_role_policy.api["api"].policy).Statement : try(tolist(s.Action), [s.Action])]), "application-autoscaling:DescribeScalingActivities")
    )
    error_message = "Operator monitoring API role must permit read-only Application Auto Scaling describe calls."
  }
}

run "api_quota_enforced" {
  command = plan
  variables {
    site_origin                     = "https://example.cloudfront.net"
    cursor_key                      = "mock-only-key-for-terraform-test-0000"
    demo_disable_daily_upload_quota = false
  }
  assert {
    condition     = aws_lambda_function.api["api"].environment[0].variables.DAILY_UPLOAD_LIMIT == "100"
    error_message = "Explicitly disabling the demo override must restore the 100-upload daily quota."
  }
}

run "reject_prod_quota_override" {
  command = plan
  variables {
    environment                     = "prod"
    demo_disable_daily_upload_quota = true
  }
  expect_failures = [var.demo_disable_daily_upload_quota]
}

run "release_off" {
  command = plan
  assert {
    condition     = length(aws_iam_role.release) == 0 && length(aws_iam_role_policy.release) == 0 && length(aws_iam_openid_connect_provider.github) == 0
    error_message = "A normal plan must leave GitHub access off."
  }
}

run "preserve_legacy_bootstrap" {
  assert {
    condition = (
      local.bootstrap_environment.MAX_IMAGE_BYTES == "10485760" &&
      !can(local.bootstrap_environment.ENABLE_LIVENESS) &&
      aws_ecs_task_definition.worker.skip_destroy
    )
    error_message = "Keep the original phase7 rollback configuration intact."
  }
}

run "commit_image_probe" {
  variables {
    worker_image_tag = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    enable_liveness  = true
  }
  assert {
    condition = (
      local.bootstrap_environment.MAX_IMAGE_BYTES == "26214400" &&
      local.bootstrap_environment.MAX_IMAGE_PIXELS == "16000000" &&
      local.bootstrap_environment.ENABLE_LIVENESS == "true" &&
      jsondecode(aws_ecs_task_definition.worker.container_definitions)[0].healthCheck == {
        command = ["CMD", "python", "-m", "worker.health"], interval = 30, timeout = 5, retries = 3, startPeriod = 60
      }
    )
    error_message = "Require the live probe and correct limits for commit images."
  }
}

run "legacy_has_no_probe" {
  command = plan
  variables { enable_liveness = true }
  expect_failures = [var.enable_liveness]
}

run "release_requires_workflow_pin" {
  command = plan
  variables {
    enable_worker_release = true
  }
  expect_failures = [var.release_workflow_sha]
}

run "reject_mutable_workflow_ref" {
  command = plan
  variables {
    enable_worker_release = true
    release_workflow_sha  = "refs/heads/main"
  }
  expect_failures = [var.release_workflow_sha]
}

run "reject_different_workflow_commit" {
  command = plan
  variables {
    enable_worker_release = true
    release_workflow_sha  = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
  }
  expect_failures = [var.release_workflow_sha]
}

run "release_scope" {
  variables {
    enable_worker_release = true
    release_workflow_sha  = "33361c77a68dbea4e344855c9d088ffb5662ca43"
  }
  assert {
    condition = (
      length(aws_iam_openid_connect_provider.github) == 1 &&
      length(aws_iam_role.release) == 3 && length(aws_iam_role_policy.release) == 3 &&
      alltrue([for stage in ["publish", "register", "deploy"] :
        aws_iam_role.release[stage].name == "pixelflow-dev-worker-${stage}" &&
        aws_iam_role_policy.release[stage].role == aws_iam_role.release[stage].name &&
        jsondecode(aws_iam_role.release[stage].assume_role_policy).Statement == [{
          Action    = "sts:AssumeRoleWithWebIdentity"
          Effect    = "Allow"
          Principal = { Federated = aws_iam_openid_connect_provider.github[0].arn }
          Condition = { StringEquals = {
            "token.actions.githubusercontent.com:sub"                 = "repo:SyedAsad108@181968760/PixelFlow@1494242301:environment:worker-production"
            "token.actions.githubusercontent.com:aud"                 = "sts.amazonaws.com"
            "token.actions.githubusercontent.com:ref"                 = "refs/heads/main"
            "token.actions.githubusercontent.com:environment"         = "worker-production"
            "token.actions.githubusercontent.com:repository_id"       = "1494242301"
            "token.actions.githubusercontent.com:repository_owner_id" = "181968760"
            "token.actions.githubusercontent.com:job_workflow_ref"    = "SyedAsad108/PixelFlow/.github/workflows/worker-${stage}.yml@33361c77a68dbea4e344855c9d088ffb5662ca43"
          } }
        }]
      ])
    )
    error_message = "Each role needs its own exact pinned reusable job plus all repository, environment and ref conditions."
  }

  # Inspect the actual role grants with no session policy supplied.
  assert {
    condition = alltrue([for stage, actions in {
      publish  = ["ecr:GetAuthorizationToken", "ecr:BatchCheckLayerAvailability", "ecr:InitiateLayerUpload", "ecr:UploadLayerPart", "ecr:CompleteLayerUpload", "ecr:PutImage", "ecr:BatchGetImage", "ecr:DescribeRepositories"]
      register = ["ecr:BatchGetImage", "ecs:DescribeTaskDefinition", "ecs:DescribeServices", "ecs:RegisterTaskDefinition", "ecs:TagResource", "iam:PassRole"]
      deploy   = ["ecr:BatchGetImage", "ecs:DescribeTaskDefinition", "ecs:DescribeServices", "ecs:ListTasks", "ecs:DescribeTasks", "logs:GetLogEvents"]
    } : toset(flatten([for statement in jsondecode(aws_iam_role_policy.release[stage].policy).Statement : statement.Action if statement.Effect == "Allow"])) == toset(actions)])
    error_message = "Base role permissions escaped their stage, changed or gained role chaining."
  }
  assert {
    condition = (
      local.release_statements.publish[1].Resource == "arn:aws:ecr:ap-south-1:123456789012:repository/${aws_ecr_repository.worker.name}" &&
      local.release_statements.register[3].Resource == local.revisions &&
      local.release_statements.register[4].Condition.StringEquals["ecs:CreateAction"] == "RegisterTaskDefinition" &&
      local.release_statements.register[5].Condition.StringEquals["iam:PassedToService"] == "ecs-tasks.amazonaws.com" &&
      local.release_statements.register[5].Resource == [for role in [aws_iam_role.execution.name, aws_iam_role.task.name] : "arn:aws:iam::123456789012:role/${role}"] &&
      length(local.approved_worker_arns) == 0 &&
      contains(jsondecode(aws_iam_role_policy.release["deploy"].policy).Statement, {
        Sid = "BlockDeploymentUntilApproved", Effect = "Deny", Action = "ecs:UpdateService", Resource = "*"
      }) &&
      local.release_statements.deploy[3].Condition.ArnEquals["ecs:cluster"] == "arn:aws:ecs:ap-south-1:123456789012:cluster/${aws_ecs_cluster.worker.name}" &&
      local.worker_environment.MAX_IMAGE_BYTES == "26214400" &&
      local.worker_environment.MAX_IMAGE_PIXELS == "16000000" &&
      aws_ecs_service.worker.deployment_minimum_healthy_percent == 100 &&
      aws_ecs_service.worker.deployment_maximum_percent == 200 &&
      one(aws_ecs_service.worker.deployment_circuit_breaker).rollback
    )
    error_message = "Check the release subject, service, roles and worker safety settings."
  }
}

# Synthetic revisions only. Match every UpdateService statement from the
# rendered base role, with no STS session policy or GitHub checks involved.
run "approved_rollback_and_candidate" {
  variables {
    enable_worker_release     = true
    release_workflow_sha      = "33361c77a68dbea4e344855c9d088ffb5662ca43"
    approved_worker_revisions = [901, 947]
  }
  assert {
    condition = alltrue([for stage, actions in {
      publish  = ["ecr:GetAuthorizationToken", "ecr:BatchCheckLayerAvailability", "ecr:InitiateLayerUpload", "ecr:UploadLayerPart", "ecr:CompleteLayerUpload", "ecr:PutImage", "ecr:BatchGetImage", "ecr:DescribeRepositories"]
      register = ["ecr:BatchGetImage", "ecs:DescribeTaskDefinition", "ecs:DescribeServices", "ecs:RegisterTaskDefinition", "ecs:TagResource", "iam:PassRole"]
      deploy   = ["ecr:BatchGetImage", "ecs:DescribeTaskDefinition", "ecs:DescribeServices", "ecs:ListTasks", "ecs:DescribeTasks", "logs:GetLogEvents", "ecs:UpdateService", "iam:PassRole"]
    } : toset(flatten([for s in jsondecode(aws_iam_role_policy.release[stage].policy).Statement : s.Action if s.Effect == "Allow"])) == toset(actions)])
    error_message = "Approval must not change other grants or introduce IAM writes, role chaining or state access."
  }
  assert {
    condition = [for s in jsondecode(aws_iam_role_policy.release["deploy"].policy).Statement : s if s.Action == "iam:PassRole"] == [{
      Sid       = "PassApprovedWorkerRoles", Effect = "Allow", Action = "iam:PassRole"
      Resource  = ["arn:aws:iam::123456789012:role/pixelflow-dev-worker-execution", "arn:aws:iam::123456789012:role/pixelflow-dev-worker-task"]
      Condition = { StringEquals = { "iam:PassedToService" = "ecs-tasks.amazonaws.com" } }
    }]
    error_message = "UpdateService can pass only the two existing worker roles to ECS tasks."
  }
  assert {
    condition = [for s in jsondecode(aws_iam_role_policy.release["deploy"].policy).Statement : s if s.Action == "ecs:UpdateService"] == [
      {
        Sid         = "DenyOtherServices", Action = "ecs:UpdateService", Effect = "Deny"
        NotResource = "arn:aws:ecs:ap-south-1:123456789012:service/pixelflow-dev/pixelflow-dev-worker"
      },
      {
        Sid       = "DenyMissingTaskDefinition", Action = "ecs:UpdateService", Effect = "Deny"
        Resource  = local.release_service
        Condition = { Null = { "ecs:task-definition" = "true" } }
      },
      {
        Sid       = "DenyUnapprovedWorkerRevisions", Action = "ecs:UpdateService", Effect = "Deny"
        Resource  = local.release_service
        Condition = { ArnNotEquals = { "ecs:task-definition" = [for n in [901, 947] : "arn:aws:ecs:ap-south-1:123456789012:task-definition/pixelflow-dev-worker:${n}"] } }
      },
      {
        Sid      = "UpdateOnlyApprovedWorkerRevisions", Action = "ecs:UpdateService", Effect = "Allow"
        Resource = local.release_service
        Condition = {
          ArnEquals    = { "ecs:task-definition" = [for n in [901, 947] : "arn:aws:ecs:ap-south-1:123456789012:task-definition/pixelflow-dev-worker:${n}"] }
          BoolIfExists = { "ecs:enable-execute-command" = "false" }
          StringEquals = { "aws:RequestedRegion" = "ap-south-1" }
        }
      }
    ]
    error_message = "Only the exact candidate and rollback pair may be deployed. Reject other services and absent or unapproved definitions."
  }
  assert {
    # Evaluate the resource and ARN comparisons above for requests in Mumbai with Exec off.
    condition = alltrue([for updates in [{
      for s in jsondecode(aws_iam_role_policy.release["deploy"].policy).Statement : s.Sid => s if s.Action == "ecs:UpdateService"
      }] : alltrue([for request in [
        { service = local.release_service, task = "pixelflow-dev-worker:901", allowed = true },
        { service = local.release_service, task = "pixelflow-dev-worker:947", allowed = true },
        { service = local.release_service, task = "pixelflow-dev-worker:948", allowed = false },
        { service = local.release_service, task = "another-family:947", allowed = false },
        { service = local.release_service, task = null, allowed = false },
        { service = "${local.ecs_prefix}:service/pixelflow-dev/other", task = "pixelflow-dev-worker:947", allowed = false }
        ] : request.allowed == (
        request.service == updates.DenyOtherServices.NotResource &&
        request.service == updates.UpdateOnlyApprovedWorkerRevisions.Resource &&
        (request.task != null || updates.DenyMissingTaskDefinition.Condition.Null["ecs:task-definition"] != "true") &&
        alltrue([for arns in [
          updates.UpdateOnlyApprovedWorkerRevisions.Condition.ArnEquals["ecs:task-definition"],
          updates.DenyUnapprovedWorkerRevisions.Condition.ArnNotEquals["ecs:task-definition"]
        ] : contains(arns, "${local.ecs_prefix}:task-definition/${coalesce(request.task, "missing")}")])
      )
    ])])
    error_message = "Base-role service and revision authorization matrix failed."
  }
}

run "reject_invalid_revisions" {
  command = plan
  variables { approved_worker_revisions = [0, 1.5] }
  expect_failures = [var.approved_worker_revisions]
}

run "reject_overbroad_approval" {
  command = plan
  variables { approved_worker_revisions = [901, 947, 948] }
  expect_failures = [var.approved_worker_revisions]
}
run "reject_demo" {
  command = plan
  variables {
    environment           = "demo"
    enable_worker_release = true
    release_workflow_sha  = "33361c77a68dbea4e344855c9d088ffb5662ca43"
  }
  expect_failures = [var.enable_worker_release]
}
