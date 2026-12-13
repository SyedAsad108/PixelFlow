"""Limit each requested STS session to the approved subset of the deployment role."""

import json
import os
import re


def session_policy(operation, account, previous="", candidate=""):
    if not re.fullmatch(r"[0-9]{12}", account):
        raise ValueError("Invalid account")
    name = "pixelflow-dev-worker"
    region = "ap-south-1"
    repo = f"arn:aws:ecr:{region}:{account}:repository/{name}"
    ecs = f"arn:aws:ecs:{region}:{account}"
    family = f"{ecs}:task-definition/{name}:"
    service = f"{ecs}:service/pixelflow-dev/{name}"
    statements = []

    def allow(actions, resource, **conditions):
        rule = {"Effect": "Allow", "Action": actions.split(), "Resource": resource}
        if conditions:
            rule["Condition"] = conditions
        statements.append(rule)

    if operation == "publish":
        allow("ecr:GetAuthorizationToken", "*")
        allow(
            "ecr:BatchCheckLayerAvailability ecr:InitiateLayerUpload ecr:UploadLayerPart "
            "ecr:CompleteLayerUpload ecr:PutImage ecr:BatchGetImage ecr:DescribeRepositories",
            repo,
        )
    elif operation in {"register", "deploy", "rehearse"}:
        if not re.fullmatch("[1-9][0-9]*", previous):
            raise ValueError("Require the current revision")
        allow("ecr:BatchGetImage", repo)
        allow("ecs:DescribeTaskDefinition", "*")
        allow("ecs:DescribeServices", service)
        # ECS validates both roles on UpdateService as well as on registration.
        allow(
            "iam:PassRole",
            [f"arn:aws:iam::{account}:role/{name}-{suffix}" for suffix in ("task", "execution")],
            StringEquals={"iam:PassedToService": "ecs-tasks.amazonaws.com"},
        )
        if operation == "register":
            allow("ecs:RegisterTaskDefinition ecs:TagResource", family + "*")
        else:
            if not re.fullmatch("[1-9][0-9]*", candidate) or previous == candidate:
                raise ValueError("A different numeric candidate is required")
            allow(
                "ecs:UpdateService",
                service,
                ArnEquals={"ecs:task-definition": [family + previous, family + candidate]},
            )
            allow("ecs:ListTasks", "*")
            allow("ecs:DescribeTasks", f"{ecs}:task/pixelflow-dev/*")
            allow(
                "logs:GetLogEvents",
                f"arn:aws:logs:{region}:{account}:log-group:/ecs/{name}:log-stream:ecs/worker/*",
            )
    else:
        raise ValueError("Unsupported operation")
    policy = json.dumps({"Version": "2012-10-17", "Statement": statements}, separators=(",", ":"))
    if len(policy) > 2048:
        raise ValueError("Session policy too large")
    return policy


if __name__ == "__main__":
    policy = session_policy(
        os.environ["OPERATION"], os.environ["TARGET_ACCOUNT"], os.environ["PREVIOUS"], os.environ["CANDIDATE"]
    )
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as out:
        print("policy=" + policy, file=out)
