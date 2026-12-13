# Opt in only after protecting the github environment and reviewing a state-backed plan.
variable "enable_worker_release" {
  type    = bool
  default = false
  validation {
    condition     = !var.enable_worker_release || (var.environment == "dev" && var.aws_region == "ap-south-1")
    error_message = "The worker workflow targets dev in Mumbai only."
  }
}

locals {
  oidc_host = "token.actions.githubusercontent.com"
  # The repository's immutable subject prefix comes from actions/oidc/customization/sub.
  release_subject = "repo:SyedAsad108@181968760/PixelFlow@1494242301:environment:worker-production"
  ecs_prefix      = "arn:aws:ecs:${var.aws_region}:${var.expected_account_id}"
  revisions       = "${local.ecs_prefix}:task-definition/${local.worker_name}:*"
  release_policy = {
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "RegionalAPIsWithoutResourceScope", Effect = "Allow", Resource = "*"
        Action    = ["ecr:GetAuthorizationToken", "ecs:DescribeTaskDefinition"]
        Condition = { StringEquals = { "aws:RequestedRegion" = var.aws_region } }
      },
      {
        Sid = "PublishWorker", Effect = "Allow", Resource = aws_ecr_repository.worker.arn
        Action = [
          "ecr:BatchCheckLayerAvailability", "ecr:InitiateLayerUpload", "ecr:UploadLayerPart",
          "ecr:CompleteLayerUpload", "ecr:PutImage", "ecr:BatchGetImage", "ecr:DescribeRepositories"
        ]
      },
      {
        Sid       = "RegisterWorker", Effect = "Allow", Action = "ecs:RegisterTaskDefinition", Resource = local.revisions
        Condition = { BoolIfExists = { "ecs:privileged" = "false" } }
      },
      {
        Sid       = "PreserveTagsOnRegistration", Effect = "Allow", Action = "ecs:TagResource", Resource = local.revisions
        Condition = { StringEquals = { "ecs:CreateAction" = "RegisterTaskDefinition" } }
      },
      {
        Sid       = "PassWorkerRoles", Effect = "Allow", Action = "iam:PassRole"
        Resource  = [aws_iam_role.execution.arn, aws_iam_role.task.arn]
        Condition = { StringEquals = { "iam:PassedToService" = "ecs-tasks.amazonaws.com" } }
      },
      {
        Sid = "UpdateWorker", Effect = "Allow", Action = "ecs:UpdateService", Resource = aws_ecs_service.worker.id
        Condition = {
          ArnLike      = { "ecs:task-definition" = local.revisions }
          BoolIfExists = { "ecs:enable-execute-command" = "false" }
        }
      },
      {
        Sid = "ReadWorker", Effect = "Allow", Action = "ecs:DescribeServices", Resource = aws_ecs_service.worker.id
      },
      {
        Sid       = "ListClusterTasks", Effect = "Allow", Action = "ecs:ListTasks", Resource = "*"
        Condition = { ArnEquals = { "ecs:cluster" = aws_ecs_cluster.worker.arn } }
      },
      {
        Sid      = "VerifyTasks", Effect = "Allow", Action = "ecs:DescribeTasks"
        Resource = "${local.ecs_prefix}:task/${local.prefix}/*"
      },
      {
        Sid      = "RuntimeLimits", Effect = "Allow", Action = "logs:GetLogEvents"
        Resource = "arn:aws:logs:${var.aws_region}:${var.expected_account_id}:log-group:/ecs/${local.worker_name}:log-stream:ecs/worker/*"
      }
    ]
  }
}

resource "aws_iam_openid_connect_provider" "github" {
  count          = var.enable_worker_release ? 1 : 0
  url            = "https://${local.oidc_host}"
  client_id_list = ["sts.amazonaws.com"]
}

resource "aws_iam_role" "release" {
  count = var.enable_worker_release ? 1 : 0
  name  = "${local.worker_name}-release"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = aws_iam_openid_connect_provider.github[0].arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "${local.oidc_host}:aud"                 = "sts.amazonaws.com"
          "${local.oidc_host}:sub"                 = local.release_subject
          "${local.oidc_host}:ref"                 = "refs/heads/main"
          "${local.oidc_host}:repository_id"       = "1494242301"
          "${local.oidc_host}:repository_owner_id" = "181968760"
          "${local.oidc_host}:environment"         = "worker-production"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "release" {
  count  = var.enable_worker_release ? 1 : 0
  role   = aws_iam_role.release[0].name
  name   = "publish-and-roll-worker"
  policy = jsonencode(local.release_policy)
}
