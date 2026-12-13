variable "worker_mode" {
  type        = string
  default     = "one"
  description = "When run_worker is true, choose a fixed baseline or queue-driven scaling."
  validation {
    condition     = contains(["one", "five", "auto"], var.worker_mode)
    error_message = "Choose one, five or auto."
  }
}

variable "demo_processing_delay" {
  type        = number
  default     = 0
  description = "Artificial seconds per image for explicitly labelled demonstrations only."
  validation {
    condition     = var.demo_processing_delay >= 0 && var.demo_processing_delay <= 10
    error_message = "Choose 0 to 10 seconds, and use 0 for benchmarks."
  }
}

locals {
  scaling = var.run_worker && var.worker_mode == "auto"
  minimum = !var.run_worker ? 0 : var.worker_mode == "five" ? 5 : 1
  maximum = local.scaling ? 5 : local.minimum
}

# One owner of capacity after service creation. Changing min/max also clamps
# the existing task count. Equal bounds and no policies give fixed baselines.
resource "aws_appautoscaling_target" "worker" {
  resource_id        = "service/${aws_ecs_cluster.worker.name}/${aws_ecs_service.worker.name}"
  service_namespace  = "ecs"
  scalable_dimension = "ecs:service:DesiredCount"
  min_capacity       = local.minimum
  max_capacity       = local.maximum
}

resource "aws_appautoscaling_policy" "out" {
  count              = local.scaling ? 1 : 0
  name               = "${local.prefix}-queue-out"
  policy_type        = "StepScaling"
  resource_id        = aws_appautoscaling_target.worker.resource_id
  scalable_dimension = aws_appautoscaling_target.worker.scalable_dimension
  service_namespace  = aws_appautoscaling_target.worker.service_namespace
  step_scaling_policy_configuration {
    adjustment_type         = "ChangeInCapacity"
    metric_aggregation_type = "Maximum"
    cooldown                = 60
    # The alarm threshold is 51. Intervals are offsets from it, not raw counts.
    step_adjustment {
      metric_interval_lower_bound = 0
      metric_interval_upper_bound = 150
      scaling_adjustment          = 1
    }
    step_adjustment {
      metric_interval_lower_bound = 150
      metric_interval_upper_bound = 450
      scaling_adjustment          = 2
    }
    step_adjustment {
      metric_interval_lower_bound = 450
      scaling_adjustment          = 4
    }
  }
}

resource "aws_appautoscaling_policy" "in" {
  count              = local.scaling ? 1 : 0
  name               = "${local.prefix}-queue-in"
  policy_type        = "StepScaling"
  resource_id        = aws_appautoscaling_target.worker.resource_id
  scalable_dimension = aws_appautoscaling_target.worker.scalable_dimension
  service_namespace  = aws_appautoscaling_target.worker.service_namespace
  step_scaling_policy_configuration {
    adjustment_type         = "ChangeInCapacity"
    metric_aggregation_type = "Maximum"
    cooldown                = 60
    step_adjustment {
      metric_interval_upper_bound = 0
      scaling_adjustment          = -1
    }
  }
}
