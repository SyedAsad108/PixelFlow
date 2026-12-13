provider "aws" {
  region              = var.aws_region
  allowed_account_ids = [var.expected_account_id]

  default_tags {
    tags = {
      Project     = "PixelFlow"
      Environment = var.environment
      ManagedBy   = "Terraform"
    }
  }
}

locals {
  prefix = "pixelflow-${var.environment}"
  # Stable, globally unlikely to collide, without embedding the account ID in URLs.
  suffix = substr(sha256("${var.expected_account_id}:${var.aws_region}:${local.prefix}"), 0, 12)
  buckets = {
    input  = "${local.prefix}-originals-${local.suffix}"
    output = "${local.prefix}-thumbnails-${local.suffix}"
  }
}
