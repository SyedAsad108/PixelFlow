resource "aws_s3_bucket" "images" {
  for_each      = local.buckets
  bucket        = each.value
  force_destroy = false
}

resource "aws_s3_bucket_public_access_block" "images" {
  for_each                = aws_s3_bucket.images
  bucket                  = each.value.id
  block_public_acls       = true
  ignore_public_acls      = true
  block_public_policy     = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "images" {
  for_each = aws_s3_bucket.images
  bucket   = each.value.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "images" {
  for_each = aws_s3_bucket.images
  bucket   = each.value.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = var.enable_kms_cmk ? "aws:kms" : "AES256"
      kms_master_key_id = local.kms_key_arn
    }
    bucket_key_enabled = var.enable_kms_cmk
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "images" {
  for_each = var.s3_expiration_days > 0 ? aws_s3_bucket.images : {}
  bucket   = each.value.id

  rule {
    id     = "expire-objects"
    status = "Enabled"
    expiration {
      days = var.s3_expiration_days
    }
  }
}

resource "aws_s3_bucket_policy" "https" {
  for_each = aws_s3_bucket.images
  bucket   = each.value.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "DenyInsecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [each.value.arn, "${each.value.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
  depends_on = [aws_s3_bucket_public_access_block.images]
}

# S3 validates the destination by publishing a test event when the rule is saved.
resource "aws_s3_bucket_notification" "uploads" {
  bucket = aws_s3_bucket.images["input"].id

  queue {
    id        = "image-uploads"
    queue_arn = aws_sqs_queue.jobs.arn
    events    = ["s3:ObjectCreated:*"]
  }

  depends_on = [aws_sqs_queue_policy.uploads, aws_sqs_queue_redrive_allow_policy.failed]
}
