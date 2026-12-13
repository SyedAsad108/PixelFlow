variable "run_worker" {
  description = "Enable the selected worker mode. False sets both capacity bounds to zero."
  type        = bool
  default     = false
}

variable "enable_liveness" {
  type    = bool
  default = false
  validation {
    condition     = !var.enable_liveness || startswith(var.worker_image_tag, "phase8-") || can(regex("^[a-f0-9]{40}$", var.worker_image_tag))
    error_message = "Only verified phase8 or immutable commit images support the probe."
  }
}

variable "worker_image_tag" {
  description = "Immutable ECR release tag, resolved to a digest before starting tasks."
  type        = string
  default     = "phase7-b156740a5ba7"
}

# On a fresh account, create the repository and push the image first.
data "aws_ecr_image" "worker" {
  repository_name = aws_ecr_repository.worker.name
  image_tag       = var.worker_image_tag
}

resource "aws_cloudwatch_log_group" "worker" {
  name              = "/ecs/${local.worker_name}"
  retention_in_days = var.log_retention_days
}

resource "aws_ecs_cluster" "worker" {
  name = local.prefix

  # Only pay for classic Container Insights during supervised runs.
  setting {
    name  = "containerInsights"
    value = var.run_worker ? "enabled" : "disabled"
  }
  depends_on = [aws_cloudwatch_log_group.performance]
}

locals {
  worker_environment = merge(var.enable_liveness ? { ENABLE_LIVENESS = "true" } : {}, {
    AWS_REGION         = var.aws_region
    INPUT_BUCKET       = aws_s3_bucket.images["input"].bucket
    OUTPUT_BUCKET      = aws_s3_bucket.images["output"].bucket
    QUEUE_URL          = aws_sqs_queue.jobs.id
    DYNAMODB_TABLE     = aws_dynamodb_table.jobs.name
    EXPECTED_TASK_ROLE = aws_iam_role.task.name
    THUMBNAIL_WIDTH    = "300"
    THUMBNAIL_HEIGHT   = "300"
    JPEG_QUALITY       = "85"
    # Desired bootstrap configuration. CD migrates the existing service separately.
    MAX_IMAGE_BYTES       = "26214400"
    MAX_IMAGE_PIXELS      = "16000000"
    DEMO_PROCESSING_DELAY = tostring(var.demo_processing_delay)
  })
  worker_image = "${aws_ecr_repository.worker.repository_url}@${data.aws_ecr_image.worker.image_digest}"
  # Preserve the original 10 MiB bootstrap revision as a rollback target.
  # CD owns the service revision and registers the new 25 MiB worker independently.
  bootstrap_environment = merge(local.worker_environment, var.worker_image_tag == "phase7-b156740a5ba7" ? { MAX_IMAGE_BYTES = "10485760" } : {})
}

resource "aws_ecs_task_definition" "worker" {
  skip_destroy = true
  lifecycle {
    create_before_destroy = true
  }
  family                   = local.worker_name
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn
  runtime_platform {
    cpu_architecture        = "X86_64"
    operating_system_family = "LINUX"
  }
  container_definitions = jsonencode([merge({
    name                   = "worker"
    image                  = local.worker_image
    essential              = true
    readonlyRootFilesystem = true
    user                   = "10001:10001"
    stopTimeout            = 90
    # Match ECS's normalized empty lists to avoid spurious new revisions on refresh.
    linuxParameters = { capabilities = { add = [], drop = ["ALL"] } }
    mountPoints     = []
    portMappings    = []
    systemControls  = []
    volumesFrom     = []
    environment     = [for name, value in local.bootstrap_environment : { name = name, value = value }]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.worker.name
        awslogs-region        = var.aws_region
        awslogs-stream-prefix = "ecs"
      }
    }
    }, var.enable_liveness ? { healthCheck = {
      command = ["CMD", "python", "-m", "worker.health"], interval = 30, timeout = 5, retries = 3, startPeriod = 60
  } } : {})])
}

resource "aws_ecs_service" "worker" {
  name                               = local.worker_name
  cluster                            = aws_ecs_cluster.worker.id
  task_definition                    = aws_ecs_task_definition.worker.arn
  desired_count                      = local.minimum
  launch_type                        = "FARGATE"
  wait_for_steady_state              = true
  deployment_minimum_healthy_percent = 100
  deployment_maximum_percent         = 200

  lifecycle {
    # Application Auto Scaling owns capacity. CD owns revisions after bootstrap.
    ignore_changes = [desired_count, task_definition]
  }

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
  network_configuration {
    subnets          = aws_subnet.public[*].id
    security_groups  = [aws_security_group.worker.id]
    assign_public_ip = true
  }

  depends_on = [
    aws_iam_role_policy.execution, aws_iam_role_policy.task,
    aws_route_table_association.public, aws_s3_bucket_notification.uploads,
    aws_cloudwatch_log_metric_filter.worker
  ]
}

output "worker_service" {
  value = {
    cluster   = aws_ecs_cluster.worker.name
    service   = aws_ecs_service.worker.name
    log_group = aws_cloudwatch_log_group.worker.name
    task_role = aws_iam_role.task.name
    digest    = data.aws_ecr_image.worker.image_digest
    minimum   = local.minimum
    maximum   = local.maximum
  }
}
