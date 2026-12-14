locals {
  kms_key_arn = var.enable_kms_cmk ? aws_kms_key.pixelflow[0].arn : null
}

resource "aws_kms_key" "pixelflow" {
  count                   = var.enable_kms_cmk ? 1 : 0
  description             = "Shared customer-managed key for PixelFlow (${var.environment})."
  deletion_window_in_days = 14
  enable_key_rotation     = true

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "EnableAccountRootAdministration"
        Effect    = "Allow"
        Principal = { AWS = "arn:aws:iam::${var.expected_account_id}:root" }
        Action    = "kms:*"
        Resource  = "*"
      },
      {
        Sid    = "AllowRegionalAWSServices"
        Effect = "Allow"
        Principal = {
          Service = [
            "s3.amazonaws.com",
            "sqs.amazonaws.com",
            "sns.amazonaws.com",
            "dynamodb.amazonaws.com",
            "logs.${var.aws_region}.amazonaws.com"
          ]
        }
        Action = [
          "kms:Encrypt*",
          "kms:Decrypt*",
          "kms:ReEncrypt*",
          "kms:GenerateDataKey*",
          "kms:DescribeKey"
        ]
        Resource = "*"
        Condition = {
          StringEquals = { "aws:SourceAccount" = var.expected_account_id }
        }
      }
    ]
  })
}

resource "aws_kms_alias" "pixelflow" {
  count         = var.enable_kms_cmk ? 1 : 0
  name          = "alias/${local.prefix}"
  target_key_id = aws_kms_key.pixelflow[0].key_id
}
