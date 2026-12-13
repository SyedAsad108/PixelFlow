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
  name  = "pixelflow-dev-web-ae8b2ae7e6ad"
  build = "${path.module}/../../frontend/dist"
  mime  = { html = "text/html; charset=utf-8", css = "text/css", js = "text/javascript", svg = "image/svg+xml", woff2 = "font/woff2" }
  files = fileset(local.build, "**")
  allow = "^(index[.]html|mark[.]svg|assets/(index-[a-zA-Z0-9_-]+[.](js|css)|inter-[a-z-]+-[a-zA-Z0-9_-]+[.]woff2))$"
}

resource "aws_s3_bucket" "web" {
  bucket        = local.name
  force_destroy = false
  lifecycle {
    precondition {
      condition     = contains(local.files, "index.html") && length(fileset(local.build, "assets/*.js")) > 0 && alltrue([for key in local.files : can(regex(local.allow, key))]) && strcontains(file("${local.build}/index.html"), "Content-Security-Policy")
      error_message = "Only the reviewed production build can be published."
    }
  }
}

resource "aws_s3_bucket_public_access_block" "web" {
  bucket                  = aws_s3_bucket.web.id
  block_public_acls       = true
  ignore_public_acls      = true
  block_public_policy     = false
  restrict_public_buckets = false
}
resource "aws_s3_bucket_ownership_controls" "web" {
  bucket = aws_s3_bucket.web.id
  rule { object_ownership = "BucketOwnerEnforced" }
}
resource "aws_s3_bucket_server_side_encryption_configuration" "web" {
  bucket = aws_s3_bucket.web.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
  }
}

resource "aws_s3_bucket_website_configuration" "web" {
  bucket = aws_s3_bucket.web.id
  index_document { suffix = "index.html" }
  routing_rule {
    condition { key_prefix_equals = "" }
    redirect {
      protocol           = "https"
      host_name          = aws_s3_bucket.web.bucket_regional_domain_name
      replace_key_with   = "index.html"
      http_redirect_code = "302"
    }
  }
}
resource "aws_s3_object" "asset" {
  for_each               = setsubtract(local.files, ["index.html"])
  bucket                 = aws_s3_bucket.web.id
  key                    = each.key
  source                 = "${local.build}/${each.key}"
  source_hash            = filesha256("${local.build}/${each.key}")
  content_type           = local.mime[reverse(split(".", each.key))[0]]
  cache_control          = startswith(each.key, "assets/") ? "public, max-age=31536000, immutable" : "no-cache"
  server_side_encryption = "AES256"
  depends_on             = [aws_s3_bucket_ownership_controls.web, aws_s3_bucket_server_side_encryption_configuration.web]
}
resource "aws_s3_object" "entry" {
  bucket                 = aws_s3_bucket.web.id
  key                    = "index.html"
  source                 = "${local.build}/index.html"
  source_hash            = filesha256("${local.build}/index.html")
  content_type           = local.mime.html
  cache_control          = "no-store"
  server_side_encryption = "AES256"
  depends_on             = [aws_s3_object.asset]
}
resource "aws_s3_bucket_policy" "web" {
  bucket = aws_s3_bucket.web.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Sid       = "ReadOnlyHTTPSBuild", Effect = "Allow", Principal = "*", Action = "s3:GetObject",
    Resource  = [for key in sort(tolist(local.files)) : "${aws_s3_bucket.web.arn}/${key}"]
    Condition = { Bool = { "aws:SecureTransport" = "true" } }
  }] })
  depends_on = [aws_s3_object.entry, aws_s3_bucket_public_access_block.web]
}
output "public_url" { value = "https://${aws_s3_bucket.web.bucket_regional_domain_name}/index.html" }