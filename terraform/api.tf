# Optional backend. An absent origin leaves the service entirely unprovisioned.
variable "site_origin" {
  type    = string
  default = ""
  validation {
    condition     = var.site_origin == "" || can(regex("^https://[a-z0-9]+[.]cloudfront[.]net$", var.site_origin)) || var.site_origin == "https://pixelflow-dev-web-ae8b2ae7e6ad.s3.ap-south-1.amazonaws.com"
    error_message = "Use the exact HTTPS submission origin or a single HTTPS CloudFront origin."
  }
}
variable "cursor_key" {
  type      = string
  sensitive = true
  ephemeral = true
  default   = ""
  validation {
    condition     = var.site_origin == "" || try(length(var.cursor_key) >= 32, false)
    error_message = "Supply an ephemeral random cursor key for the API."
  }
}
variable "demo_disable_daily_upload_quota" {
  description = "Disable the daily signed-upload count for demonstration environments (set false to enforce 100/day)."
  type        = bool
  default     = true
  validation {
    condition     = !var.demo_disable_daily_upload_quota || contains(["dev", "demo"], var.environment)
    error_message = "The daily upload quota override is available only in dev or demo."
  }
}
locals {
  api_enabled = var.site_origin != ""
  login_url   = endswith(var.site_origin, ".amazonaws.com") ? "${var.site_origin}/index.html" : "${var.site_origin}/"
  api         = local.api_enabled ? toset(["api"]) : toset([])
  api_zip     = "${path.module}/../artifacts/api.zip"
  api_name    = "${local.prefix}-api"
  endpoints   = toset(["GET /health", "GET /metrics", "GET /images", "GET /failures", "GET /images/{imageId}", "GET /images/{imageId}/thumbnail", "GET /images/{imageId}/variants/{variantId}", "GET /batches/{batchId}", "POST /batches/{batchId}", "POST /failures/{imageId}/retry", "POST /images/upload-url", "POST /uploads", "POST /uploads/batch"])
}

resource "aws_s3_bucket_cors_configuration" "browser" {
  for_each = local.api_enabled ? local.buckets : {}
  bucket   = aws_s3_bucket.images[each.key].id
  cors_rule {
    allowed_origins = [var.site_origin]
    allowed_methods = each.key == "input" ? ["PUT"] : ["GET"]
    allowed_headers = each.key == "input" ? ["content-type", "if-none-match", "x-amz-checksum-sha256"] : ["accept"]
    max_age_seconds = 300
  }
}

resource "aws_cognito_user_pool" "users" {
  for_each       = local.api
  name           = local.api_name
  user_pool_tier = "LITE"
  admin_create_user_config { allow_admin_create_user_only = true }
  password_policy {
    minimum_length                   = 14
    require_lowercase                = true
    require_numbers                  = true
    require_symbols                  = true
    require_uppercase                = true
    temporary_password_validity_days = 1
  }
}
resource "aws_cognito_user_group" "operators" {
  for_each     = local.api
  name         = "operators"
  user_pool_id = aws_cognito_user_pool.users[each.key].id
}
resource "aws_cognito_user_pool_domain" "login" {
  for_each     = local.api
  domain       = "${local.prefix}-${local.suffix}"
  user_pool_id = aws_cognito_user_pool.users[each.key].id
}
resource "aws_cognito_resource_server" "scope" {
  for_each     = local.api
  identifier   = "pixelflow"
  name         = "PixelFlow"
  user_pool_id = aws_cognito_user_pool.users[each.key].id
  dynamic "scope" {
    for_each = toset(["images", "metrics"])
    content {
      scope_name        = scope.value
      scope_description = "PixelFlow ${scope.value}"
    }
  }
}
resource "aws_cognito_user_pool_client" "browser" {
  for_each                             = local.api
  name                                 = local.api_name
  user_pool_id                         = aws_cognito_user_pool.users[each.key].id
  generate_secret                      = false
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = ["openid", "pixelflow/images", "pixelflow/metrics"]
  supported_identity_providers         = ["COGNITO"]
  callback_urls                        = [local.login_url]
  logout_urls                          = [local.login_url]
  prevent_user_existence_errors        = "ENABLED"
  enable_token_revocation              = true
  access_token_validity                = 60
  id_token_validity                    = 60
  refresh_token_validity               = 2
  token_validity_units {
    access_token  = "minutes"
    id_token      = "minutes"
    refresh_token = "days"
  }
  depends_on = [aws_cognito_resource_server.scope]
}

resource "aws_ssm_parameter" "cursor" {
  for_each         = local.api
  name             = "/${local.prefix}/api/cursor"
  type             = "SecureString"
  value_wo         = var.cursor_key
  value_wo_version = 1
}
resource "aws_cloudwatch_log_group" "api" {
  for_each          = local.api
  name              = "/aws/lambda/${local.api_name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = local.kms_key_arn
}
resource "aws_iam_role" "api" {
  for_each = local.api
  name     = local.api_name
  assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "lambda.amazonaws.com" }
  }] })
}
resource "aws_iam_role_policy" "api" {
  for_each = local.api
  role     = aws_iam_role.api[each.key].id
  name     = "image-api"
  policy = jsonencode({ Version = "2012-10-17", Statement = concat([
    { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "${aws_cloudwatch_log_group.api[each.key].arn}:*" },
    { Effect = "Allow", Action = "ssm:GetParameter", Resource = aws_ssm_parameter.cursor[each.key].arn },
    { Effect = "Allow", Action = "s3:PutObject", Resource = "${aws_s3_bucket.images["input"].arn}/uploads/*" },
    { Effect = "Allow", Action = "s3:GetObject", Resource = "${aws_s3_bucket.images["output"].arn}/thumbnails/*" },
    { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"], Resource = aws_dynamodb_table.jobs.arn },
    { Effect = "Allow", Action = "dynamodb:Query", Resource = [for index in ["batchId-index", "owner-created-index"] : "${aws_dynamodb_table.jobs.arn}/index/${index}"] },
    { Effect = "Allow", Action = ["sqs:GetQueueAttributes", "sqs:SendMessage"], Resource = [aws_sqs_queue.jobs.arn, aws_sqs_queue.failed.arn] },
    { Effect = "Allow", Action = "ecs:DescribeServices", Resource = aws_ecs_service.worker.id },
    { Effect = "Allow", Action = ["cloudwatch:GetMetricData", "application-autoscaling:DescribeScalableTargets", "application-autoscaling:DescribeScalingActivities"], Resource = "*", Condition = { StringEquals = { "aws:RequestedRegion" = var.aws_region } } }
  ], var.enable_kms_cmk ? [{ Effect = "Allow", Action = ["kms:Decrypt", "kms:Encrypt", "kms:GenerateDataKey*"], Resource = [aws_kms_key.pixelflow[0].arn] }] : []) })
}
resource "aws_lambda_function" "api" {
  for_each         = local.api
  function_name    = local.api_name
  role             = aws_iam_role.api[each.key].arn
  runtime          = "python3.12"
  handler          = "backend.api.handler"
  timeout          = 24
  memory_size      = 256
  filename         = local.api_zip
  source_code_hash = filebase64sha256(local.api_zip)
  environment {
    variables = {
      INPUT_BUCKET       = local.buckets.input
      OUTPUT_BUCKET      = local.buckets.output
      DYNAMODB_TABLE     = aws_dynamodb_table.jobs.name
      QUEUE_URL          = aws_sqs_queue.jobs.id
      DLQ_URL            = aws_sqs_queue.failed.id
      ECS_CLUSTER        = aws_ecs_cluster.worker.name
      ECS_SERVICE        = aws_ecs_service.worker.name
      ENVIRONMENT        = var.environment
      JWT_ISSUER         = "https://${aws_cognito_user_pool.users[each.key].endpoint}"
      JWT_AUDIENCE       = aws_cognito_user_pool_client.browser[each.key].id
      OPERATOR_GROUP     = aws_cognito_user_group.operators[each.key].name
      CURSOR_PARAMETER   = aws_ssm_parameter.cursor[each.key].name
      ALLOW_UPLOADS      = tostring(var.run_worker)
      DAILY_UPLOAD_LIMIT = var.demo_disable_daily_upload_quota ? "0" : "100"
    }
  }
  depends_on = [aws_iam_role_policy.api]
}
resource "aws_apigatewayv2_api" "images" {
  for_each      = local.api
  name          = local.api_name
  protocol_type = "HTTP"
  cors_configuration {
    allow_origins = [var.site_origin]
    allow_headers = ["authorization", "content-type", "idempotency-key"]
    allow_methods = ["GET", "POST", "OPTIONS"]
    max_age       = 300
  }
}
resource "aws_apigatewayv2_authorizer" "jwt" {
  for_each         = local.api
  api_id           = aws_apigatewayv2_api.images[each.key].id
  name             = "pixelflow-jwt"
  authorizer_type  = "JWT"
  identity_sources = ["$request.header.Authorization"]
  jwt_configuration {
    issuer   = "https://${aws_cognito_user_pool.users[each.key].endpoint}"
    audience = [aws_cognito_user_pool_client.browser[each.key].id]
  }
}
resource "aws_apigatewayv2_integration" "api" {
  for_each               = local.api
  api_id                 = aws_apigatewayv2_api.images[each.key].id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.api[each.key].invoke_arn
  payload_format_version = "2.0"
  timeout_milliseconds   = 26000
}
resource "aws_apigatewayv2_route" "images" {
  for_each             = local.api_enabled ? local.endpoints : toset([])
  api_id               = aws_apigatewayv2_api.images["api"].id
  route_key            = each.key
  authorization_type   = "JWT"
  authorizer_id        = aws_apigatewayv2_authorizer.jwt["api"].id
  authorization_scopes = [each.key == "GET /metrics" ? "pixelflow/metrics" : "pixelflow/images"]
  target               = "integrations/${aws_apigatewayv2_integration.api["api"].id}"
}
resource "aws_lambda_permission" "gateway" {
  for_each       = local.api
  action         = "lambda:InvokeFunction"
  function_name  = aws_lambda_function.api[each.key].function_name
  principal      = "apigateway.amazonaws.com"
  source_account = var.expected_account_id
  source_arn     = "${aws_apigatewayv2_api.images[each.key].execution_arn}/*/*"
}
resource "aws_apigatewayv2_stage" "default" {
  for_each    = local.api
  api_id      = aws_apigatewayv2_api.images[each.key].id
  name        = "$default"
  auto_deploy = true
  default_route_settings {
    throttling_burst_limit = 100
    throttling_rate_limit  = 50
  }
  depends_on = [aws_apigatewayv2_route.images, aws_lambda_permission.gateway]
}
output "api_endpoint" { value = try(aws_apigatewayv2_api.images["api"].api_endpoint, null) }
