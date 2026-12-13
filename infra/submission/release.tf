variable "enable_site_release" {
  type    = bool
  default = false
}

locals {
  github         = "token.actions.githubusercontent.com"
  reviewed_files = [for line in split("\n", trimspace(file("${path.module}/release.sha256"))) : split("  ", line)[1]]
}

resource "aws_iam_role" "site_publish" {
  count = var.enable_site_release ? 1 : 0
  name  = "pixelflow-dev-site-publish"
  assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Effect    = "Allow"
    Principal = { Federated = "arn:aws:iam::${var.expected_account_id}:oidc-provider/${local.github}" }
    Action    = "sts:AssumeRoleWithWebIdentity"
    Condition = { StringEquals = {
      "${local.github}:aud"                 = "sts.amazonaws.com"
      "${local.github}:sub"                 = "repo:SyedAsad108@181968760/PixelFlow@1494242301:environment:worker-production"
      "${local.github}:ref"                 = "refs/heads/main"
      "${local.github}:repository_id"       = "1494242301"
      "${local.github}:repository_owner_id" = "181968760"
      "${local.github}:environment"         = "worker-production"
      "${local.github}:job_workflow_ref"    = "SyedAsad108/PixelFlow/.github/workflows/site-publish.yml@5605ddcf89cc7b1f0301afd39d152ae643094d28"
    } }
  }] })
}

resource "aws_iam_role_policy" "site_publish" {
  count = var.enable_site_release ? 1 : 0
  role  = aws_iam_role.site_publish[0].name
  name  = "approved-static-files"
  lifecycle {
    precondition {
      condition     = filesha256("${path.module}/release.sha256") == "d92f7d032bbd9e4fea7500830af6bf4cb3a7714c4555b3e48c9b16504ae07b5e" && toset(local.reviewed_files) == local.files
      error_message = "Check the independent release manifest and the live build."
    }
  }
  policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Effect    = "Allow"
    Action    = "s3:PutObject"
    Resource  = [for key in local.reviewed_files : "${aws_s3_bucket.web.arn}/${key}"]
    Condition = { StringEquals = { "s3:x-amz-server-side-encryption" = "AES256" }, Bool = { "aws:SecureTransport" = "true" } }
  }] })
}
