variable "worker_mode" {
  type        = string
  default     = "one"
  description = "When run_worker is true, choose off, one, five, auto (min 1) or auto_zero (min 0)."
  validation {
    condition     = contains(["off", "one", "five", "auto", "auto_zero"], var.worker_mode)
    error_message = "Choose off, one, five, auto or auto_zero."
  }
}

variable "max_worker_capacity" {
  type        = number
  default     = 5
  description = "Maximum running tasks allowed under auto or auto_zero scaling."
  validation {
    condition     = var.max_worker_capacity >= 1 && var.max_worker_capacity <= 50 && var.max_worker_capacity == floor(var.max_worker_capacity)
    error_message = "Choose an integer between 1 and 50."
  }
}

variable "scaling_strategy" {
  type        = string
  default     = "queue_depth"
  description = "Scale-out metric strategy: raw SQS queue_depth or backlog_per_worker."
  validation {
    condition     = contains(["queue_depth", "backlog_per_worker"], var.scaling_strategy)
    error_message = "Choose queue_depth or backlog_per_worker."
  }
}

variable "idle_scale_in_periods" {
  type        = number
  default     = 3
  description = "Consecutive 60-second zero-work windows required before scaling in."
  validation {
    condition     = var.idle_scale_in_periods >= 1 && var.idle_scale_in_periods <= 15 && var.idle_scale_in_periods == floor(var.idle_scale_in_periods)
    error_message = "Choose an integer between 1 and 15."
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
  scaling   = var.run_worker && contains(["auto", "auto_zero"], var.worker_mode)
  auto_zero = var.run_worker && var.worker_mode == "auto_zero"
  minimum   = (!var.run_worker || var.worker_mode == "off") ? 0 : var.worker_mode == "five" ? 5 : var.worker_mode == "auto_zero" ? 0 : 1
  maximum   = local.scaling ? var.max_worker_capacity : local.minimum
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

resource "aws_appautoscaling_policy" "wake" {
  count              = local.auto_zero ? 1 : 0
  name               = "${local.prefix}-wake-from-zero"
  policy_type        = "StepScaling"
  resource_id        = aws_appautoscaling_target.worker.resource_id
  scalable_dimension = aws_appautoscaling_target.worker.scalable_dimension
  service_namespace  = aws_appautoscaling_target.worker.service_namespace
  step_scaling_policy_configuration {
    adjustment_type         = "ExactCapacity"
    metric_aggregation_type = "Maximum"
    cooldown                = 30
    step_adjustment {
      metric_interval_lower_bound = 0
      metric_interval_upper_bound = var.alarm_thresholds.backlog > 1 ? var.alarm_thresholds.backlog - 1 : null
      scaling_adjustment          = 1
    }
  }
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
    cooldown                = 30
    # Steps reflect offsets above the selected threshold (20 for queue_depth, target_backlog_per_worker otherwise).
    step_adjustment {
      metric_interval_lower_bound = 0
      metric_interval_upper_bound = var.scaling_strategy == "queue_depth" ? 80 : var.alarm_thresholds.target_backlog_per_worker
      scaling_adjustment          = 1
    }
    step_adjustment {
      metric_interval_lower_bound = var.scaling_strategy == "queue_depth" ? 80 : var.alarm_thresholds.target_backlog_per_worker
      metric_interval_upper_bound = var.scaling_strategy == "queue_depth" ? 280 : var.alarm_thresholds.target_backlog_per_worker * 3
      scaling_adjustment          = 2
    }
    step_adjustment {
      metric_interval_lower_bound = var.scaling_strategy == "queue_depth" ? 280 : var.alarm_thresholds.target_backlog_per_worker * 3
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
