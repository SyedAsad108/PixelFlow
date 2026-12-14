# PixelFlow Production Environment Profile
aws_region          = "ap-south-1"
environment         = "prod"
expected_account_id = "184375956977"

# Isolated multi-AZ private networking with VPC interface & gateway endpoints
networking_profile       = "isolated"
enable_gateway_endpoints = true
enable_kms_cmk           = true
enable_dynamodb_pitr     = true

# Higher capacity, Spot-mixed cost optimization & backlog-per-worker scaling
run_worker            = true
worker_mode           = "auto"
scaling_strategy      = "backlog_per_worker"
max_worker_capacity   = 20
idle_scale_in_periods = 5
capacity_profile      = "mixed_spot"
spot_strategy = {
  on_demand_base   = 1
  on_demand_weight = 1
  spot_weight      = 3
}
worker_cpu                      = 512
worker_memory                   = 1024
log_retention_days              = 30
s3_expiration_days              = 90
ecr_retain_images               = 15
enable_liveness                 = true
enable_extended_observability   = true
enable_sns_alerts               = true
enable_dlq_reconciler           = true
demo_disable_daily_upload_quota = false
