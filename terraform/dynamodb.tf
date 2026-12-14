# The partition key identifies one logical upload. Batch reads use the GSI.
resource "aws_dynamodb_table" "jobs" {
  name         = "${local.prefix}-jobs"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "imageId"

  attribute {
    name = "imageId"
    type = "S"
  }

  attribute {
    name = "batchId"
    type = "S"
  }

  dynamic "attribute" {
    for_each = local.api_enabled ? toset(["ownerId", "createdOrder"]) : toset([])
    content {
      name = attribute.value
      type = "S"
    }
  }
  dynamic "global_secondary_index" {
    for_each = local.api
    content {
      name            = "owner-created-index"
      projection_type = "ALL"
      key_schema {
        attribute_name = "ownerId"
        key_type       = "HASH"
      }
      key_schema {
        attribute_name = "createdOrder"
        key_type       = "RANGE"
      }
    }
  }
  dynamic "ttl" {
    for_each = local.api
    content {
      attribute_name = "expiresAt"
      enabled        = true
    }
  }

  global_secondary_index {
    name            = "batchId-index"
    projection_type = "ALL"
    key_schema {
      attribute_name = "batchId"
      key_type       = "HASH"
    }
  }

  point_in_time_recovery {
    enabled = var.enable_dynamodb_pitr
  }

  dynamic "server_side_encryption" {
    for_each = var.enable_kms_cmk ? [1] : []
    content {
      enabled     = true
      kms_key_arn = local.kms_key_arn
    }
  }
}
