terraform {
  required_version = ">= 1.10, < 2.0"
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
    error_message = "Supply the verified deployment account."
  }
}

provider "aws" {
  region              = "ap-south-1"
  allowed_account_ids = [var.expected_account_id]
  default_tags {
    tags = { Project = "PixelFlow", Environment = "dev", Component = "site", ManagedBy = "Terraform" }
  }
}

locals {
  name  = "pixelflow-dev-site-${substr(sha256("${var.expected_account_id}:ap-south-1:pixelflow-dev"), 0, 12)}"
  build = "${path.module}/../../frontend/dist"
  files = fileset(local.build, "**")
  mime  = { html = "text/html; charset=utf-8", css = "text/css", js = "text/javascript", svg = "image/svg+xml", woff2 = "font/woff2", jpg = "image/jpeg", txt = "text/plain; charset=utf-8" }
  allow = "^(index[.]html|mark[.]svg|samples/CREDITS[.]txt|(samples|previews)/[a-z]+[.]jpg|assets/(index-[a-zA-Z0-9_-]+[.](js|css)|inter-[a-z-]+-[a-zA-Z0-9_-]+[.]woff2))$"
}

resource "aws_s3_bucket" "site" {
  bucket        = local.name
  force_destroy = false
  lifecycle {
    precondition {
      condition     = contains(local.files, "index.html") && length(fileset(local.build, "assets/*.js")) > 0 && alltrue([for k in local.files : can(regex(local.allow, k))])
      error_message = "Run npm ci and npm run build in frontend. Review any unexpected files before publishing."
    }
  }
}

resource "aws_s3_bucket_public_access_block" "site" {
  bucket                  = aws_s3_bucket.site.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "site" {
  bucket = aws_s3_bucket.site.id
  rule { object_ownership = "BucketOwnerEnforced" }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "site" {
  bucket = aws_s3_bucket.site.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
  }
}

resource "aws_s3_object" "asset" {
  for_each               = local.files
  bucket                 = aws_s3_bucket.site.id
  key                    = each.key
  source                 = "${local.build}/${each.key}"
  source_hash            = filesha256("${local.build}/${each.key}")
  content_type           = lookup(local.mime, reverse(split(".", each.key))[0], "application/octet-stream")
  cache_control          = startswith(each.key, "assets/") ? "public,max-age=31536000,immutable" : "public,max-age=60,must-revalidate"
  server_side_encryption = "AES256"
  depends_on             = [aws_s3_bucket_public_access_block.site, aws_s3_bucket_ownership_controls.site, aws_s3_bucket_server_side_encryption_configuration.site]
}

resource "aws_cloudfront_origin_access_control" "site" {
  name                              = local.name
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

resource "aws_cloudfront_response_headers_policy" "site" {
  name = local.name
  security_headers_config {
    content_type_options { override = true }
    frame_options {
      frame_option = "DENY"
      override     = true
    }
    referrer_policy {
      referrer_policy = "no-referrer"
      override        = true
    }
    strict_transport_security {
      access_control_max_age_sec = 31536000
      override                   = true
    }
    content_security_policy {
      content_security_policy = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; connect-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
      override                = true
    }
  }
}

resource "aws_cloudfront_distribution" "site" {
  enabled             = true
  comment             = local.name
  is_ipv6_enabled     = true
  default_root_object = "index.html"
  price_class         = "PriceClass_200"
  wait_for_deployment = true
  origin {
    domain_name              = aws_s3_bucket.site.bucket_regional_domain_name
    origin_id                = "site"
    origin_access_control_id = aws_cloudfront_origin_access_control.site.id
  }
  default_cache_behavior {
    target_origin_id       = "site"
    allowed_methods        = ["GET", "HEAD"]
    cached_methods         = ["GET", "HEAD"]
    viewer_protocol_policy = "redirect-to-https"
    compress               = true
    # AWS managed CachingOptimized. The app uses hash routing.
    cache_policy_id            = "658327ea-f89d-4fab-a63d-7e88639e58f6"
    response_headers_policy_id = aws_cloudfront_response_headers_policy.site.id
  }
  restrictions {
    geo_restriction { restriction_type = "none" }
  }
  viewer_certificate { cloudfront_default_certificate = true }
  depends_on = [aws_s3_object.asset]
}

resource "aws_s3_bucket_policy" "site" {
  bucket = aws_s3_bucket.site.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "OnlyThisDistribution"
        Effect    = "Allow"
        Principal = { Service = "cloudfront.amazonaws.com" }
        Action    = "s3:GetObject"
        Resource  = "${aws_s3_bucket.site.arn}/*"
        Condition = { StringEquals = { "AWS:SourceArn" = aws_cloudfront_distribution.site.arn } }
      },
      {
        Sid       = "DenyPlainHTTP"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:*"
        Resource  = [aws_s3_bucket.site.arn, "${aws_s3_bucket.site.arn}/*"]
        Condition = { Bool = { "aws:SecureTransport" = "false" } }
      }
    ]
  })
}
output "url" { value = "https://${aws_cloudfront_distribution.site.domain_name}" }
