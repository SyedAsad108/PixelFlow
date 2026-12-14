# PixelFlow Development / Demo Environment Profile
aws_region          = "ap-south-1"
environment         = "dev"
expected_account_id = "184375956977"

# Low-cost economy networking with free S3/DynamoDB Gateway VPC endpoints
networking_profile       = "economy"
enable_gateway_endpoints = true
enable_kms_cmk           = false
enable_dynamodb_pitr     = false

# Scale-to-zero / responsive dev configuration
run_worker                      = true
worker_mode                     = "auto_zero"
scaling_strategy                = "queue_depth"
max_worker_capacity             = 5
idle_scale_in_periods           = 5
capacity_profile                = "on_demand"
worker_cpu                      = 256
worker_memory                   = 512
log_retention_days              = 3
enable_liveness                 = true
enable_extended_observability   = true
enable_sns_alerts               = true
enable_dlq_reconciler           = true
demo_disable_daily_upload_quota = true
