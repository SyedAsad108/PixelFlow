# Bootstrap separately. Never point this root at the service or website state.
terraform {
  required_version = ">= 1.11, < 2.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
  backend "local" {}
}
variable "expected_account_id" {
  type = string
  validation {
    condition     = can(regex("^[0-9]{12}$", var.expected_account_id))
    error_message = "Verify the account before bootstrap."
  }
}
provider "aws" {
  region              = "ap-south-1"
  allowed_account_ids = [var.expected_account_id]
  default_tags {
    tags = { Project = "PixelFlow", Environment = "shared", ManagedBy = "Terraform", Component = "state" }
  }
}
resource "aws_s3_bucket" "state" {
  bucket        = "pixelflow-state-${substr(sha256("${var.expected_account_id}:ap-south-1:state"), 0, 16)}"
  force_destroy = false
  lifecycle { prevent_destroy = true }
}
resource "aws_s3_bucket_public_access_block" "state" {
  bucket                  = aws_s3_bucket.state.id
  block_public_acls       = true
  ignore_public_acls      = true
  block_public_policy     = true
  restrict_public_buckets = true
}
resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id
  versioning_configuration { status = "Enabled" }
}
resource "aws_s3_bucket_ownership_controls" "state" {
  bucket = aws_s3_bucket.state.id
  rule { object_ownership = "BucketOwnerEnforced" }
}
resource "aws_s3_bucket_server_side_encryption_configuration" "state" {
  bucket = aws_s3_bucket.state.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
  }
}
resource "aws_s3_bucket_policy" "state" {
  bucket = aws_s3_bucket.state.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Sid       = "DenyPlainHTTP", Effect = "Deny", Principal = "*", Action = "s3:*"
    Resource  = [aws_s3_bucket.state.arn, "${aws_s3_bucket.state.arn}/*"]
    Condition = { Bool = { "aws:SecureTransport" = "false" } }
  }] })
  depends_on = [aws_s3_bucket_public_access_block.state]
}
output "proposed_backend" {
  value = { for scope in ["dev", "demo", "site"] : scope => {
    bucket              = aws_s3_bucket.state.bucket
    region              = "ap-south-1"
    key                 = "${scope}/terraform.tfstate"
    encrypt             = true
    use_lockfile        = true
    allowed_account_ids = [var.expected_account_id]
  } }
}
