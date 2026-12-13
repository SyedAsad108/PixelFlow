# Opt in only after protecting the github environment and reviewing a state-backed plan.
variable "enable_worker_release" {
  type    = bool
  default = false
  validation {
    condition     = !var.enable_worker_release || (var.environment == "dev" && var.aws_region == "ap-south-1")
    error_message = "The worker workflow targets dev in Mumbai only."
  }
}

# A single reviewed source revision contains three distinct reusable workflows.
# The caller stays on main. Only the called job's identity differs by role.
variable "release_workflow_sha" {
  description = "Full reviewed commit containing the three role-specific reusable workflows."
  type        = string
  default     = ""
  validation {
    condition     = !var.enable_worker_release || var.release_workflow_sha == "33361c77a68dbea4e344855c9d088ffb5662ca43"
    error_message = "Release federation requires the exact reusable workflow commit pinned by deploy.yml."
  }
}

# Supplied only by the independent Terraform administrator after checking the
# registered definitions and ECR digests. Keep both baseline and candidate
# approved throughout a rollout. GitHub dispatch inputs never populate this.
variable "approved_worker_revisions" {
  description = "Approved worker revision numbers. Empty locks deployment. At most two for rollout and rollback."
  type        = set(number)
  default     = []
  nullable    = false
  validation {
    condition = length(var.approved_worker_revisions) <= 2 && alltrue([
      for n in var.approved_worker_revisions : try(n > 0 && n == floor(n), false)
    ])
    error_message = "Supply at most two distinct positive integer worker revisions."
  }
}

locals {
  release_stages = var.enable_worker_release ? toset(["publish", "register", "deploy"]) : toset([])
  oidc_host      = "token.actions.githubusercontent.com"
  # The repository's immutable subject prefix comes from actions/oidc/customization/sub.
  release_subject = "repo:SyedAsad108@181968760/PixelFlow@1494242301:environment:worker-production"
  ecs_prefix      = "arn:aws:ecs:${var.aws_region}:${var.expected_account_id}"
  # Registration needs the family pattern because ECS assigns the revision.
  revisions = "${local.ecs_prefix}:task-definition/${local.worker_name}:*"
  approved_worker_arns = [
    for n in var.approved_worker_revisions : "${local.ecs_prefix}:task-definition/${local.worker_name}:${n}" if n != null
  ]
  # Avoid pulling ECS, queues or the bootstrap revision into the IAM-only plan.
  release_service = "${local.ecs_prefix}:service/${local.prefix}/${local.worker_name}"
  release_ecr     = "arn:aws:ecr:${var.aws_region}:${var.expected_account_id}:repository/${local.worker_name}"
  release_roles   = [for suffix in ["execution", "task"] : "arn:aws:iam::${var.expected_account_id}:role/${local.worker_name}-${suffix}"]
  # Registration and rollout independently verify the approved tag and the current service.
  release_reads = [
    {
      Sid      = "CheckManifest", Effect = "Allow", Action = "ecr:BatchGetImage"
      Resource = local.release_ecr
    },
    {
      Sid       = "ReadCurrentRevision", Effect = "Allow", Action = "ecs:DescribeTaskDefinition", Resource = "*"
      Condition = { StringEquals = { "aws:RequestedRegion" = var.aws_region } }
    },
    {
      Sid = "ReadWorker", Effect = "Allow", Action = "ecs:DescribeServices", Resource = local.release_service
    }
  ]

  # Never render an empty IAM condition list. Explicit denies protect against
  # broader grants even if a caller omits the workflow's session restriction.
  deploy_updates = concat(
    [for rule in [
      { Sid = "BlockDeploymentUntilApproved", Effect = "Deny", Action = "ecs:UpdateService", Resource = "*" }
    ] : rule if length(local.approved_worker_arns) == 0],
    [
      {
        Sid = "DenyOtherServices", Effect = "Deny", Action = "ecs:UpdateService", NotResource = local.release_service
      },
      {
        Sid       = "DenyMissingTaskDefinition", Effect = "Deny", Action = "ecs:UpdateService", Resource = local.release_service
        Condition = { Null = { "ecs:task-definition" = "true" } }
      }
    ],
    [for rule in [
      {
        Sid       = "DenyUnapprovedWorkerRevisions", Effect = "Deny", Action = "ecs:UpdateService", Resource = local.release_service
        Condition = { ArnNotEquals = { "ecs:task-definition" = local.approved_worker_arns } }
      },
      {
        Sid = "UpdateOnlyApprovedWorkerRevisions", Effect = "Allow", Action = "ecs:UpdateService", Resource = local.release_service
        Condition = {
          ArnEquals    = { "ecs:task-definition" = local.approved_worker_arns }
          BoolIfExists = { "ecs:enable-execute-command" = "false" }
          StringEquals = { "aws:RequestedRegion" = var.aws_region }
        }
      }
    ] : rule if length(local.approved_worker_arns) > 0]
  )

  # IAM enforces these grants even when the caller supplies no session policy.
  release_statements = {
    publish = [
      {
        Sid       = "RegistryLogin", Effect = "Allow", Action = "ecr:GetAuthorizationToken", Resource = "*"
        Condition = { StringEquals = { "aws:RequestedRegion" = var.aws_region } }
      },
      {
        Sid = "PublishWorker", Effect = "Allow", Resource = local.release_ecr
        Action = [
          "ecr:BatchCheckLayerAvailability", "ecr:InitiateLayerUpload", "ecr:UploadLayerPart",
          "ecr:CompleteLayerUpload", "ecr:PutImage", "ecr:BatchGetImage", "ecr:DescribeRepositories"
        ]
      }
    ]
    register = concat(local.release_reads, [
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
        Resource  = local.release_roles
        Condition = { StringEquals = { "iam:PassedToService" = "ecs-tasks.amazonaws.com" } }
      }
    ])
    deploy = concat(local.release_reads, [
      {
        Sid       = "ListClusterTasks", Effect = "Allow", Action = "ecs:ListTasks", Resource = "*"
        Condition = { ArnEquals = { "ecs:cluster" = "${local.ecs_prefix}:cluster/${local.prefix}" } }
      },
      {
        Sid      = "VerifyTasks", Effect = "Allow", Action = "ecs:DescribeTasks"
        Resource = "${local.ecs_prefix}:task/${local.prefix}/*"
      },
      {
        Sid      = "RuntimeLimits", Effect = "Allow", Action = "logs:GetLogEvents"
        Resource = "arn:aws:logs:${var.aws_region}:${var.expected_account_id}:log-group:/ecs/${local.worker_name}:log-stream:ecs/worker/*"
      }
      ], local.deploy_updates, [for grant in [{
        Sid       = "PassApprovedWorkerRoles", Effect = "Allow", Action = "iam:PassRole"
        Resource  = local.release_roles
        Condition = { StringEquals = { "iam:PassedToService" = "ecs-tasks.amazonaws.com" } }
    }] : grant if length(local.approved_worker_arns) > 0])
  }
}

resource "aws_iam_openid_connect_provider" "github" {
  count          = var.enable_worker_release ? 1 : 0
  url            = "https://${local.oidc_host}"
  client_id_list = ["sts.amazonaws.com"]
}

resource "aws_iam_role" "release" {
  for_each = local.release_stages
  name     = "${local.worker_name}-${each.key}"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = aws_iam_openid_connect_provider.github[0].arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "${local.oidc_host}:job_workflow_ref"    = "SyedAsad108/PixelFlow/.github/workflows/worker-${each.key}.yml@${var.release_workflow_sha}"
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
  for_each = local.release_stages
  role     = aws_iam_role.release[each.key].name
  name     = "${each.key}-worker"
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = local.release_statements[each.key]
  })
}
