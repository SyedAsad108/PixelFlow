"""Explicit, supervised release only. No capacity, networking or infrastructure changes."""

import base64
import copy
import json
import os
import re
import subprocess
import tempfile
import time

import boto3
from botocore.config import Config

from scripts.check_image import inspect_image, report

REGION = "ap-south-1"
CLUSTER = "pixelflow-dev"
SERVICE = CLUSTER + "-worker"
DIGEST = r"sha256:[a-f0-9]{64}"
READ_ONLY = {
    "taskDefinitionArn",
    "revision",
    "status",
    "requiresAttributes",
    "compatibilities",
    "registeredAt",
    "registeredBy",
    "deregisteredAt",
    "deleteRequestedAt",
}


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def revision(document, image):
    """Keep all registration fields, failing closed on new unsupported ECS response fields."""
    task = copy.deepcopy(document["taskDefinition"])
    require(task["status"] == "ACTIVE" and task["family"] == SERVICE, "Inactive or unrelated revision")
    for key in READ_ONLY:
        task.pop(key, None)
    task["tags"] = [t for t in document.get("tags", []) if not t["key"].lower().startswith("aws:")]
    (worker,) = task["containerDefinitions"]
    env = {e["name"]: e["value"] for e in worker["environment"]}
    require(
        len(env) == len(worker["environment"]) and env.get("MAX_IMAGE_BYTES") == "10485760",
        "Review the worker byte limit separately",
    )
    require(
        worker["name"] == "worker"
        and worker["essential"]
        and worker["readonlyRootFilesystem"]
        and worker["user"] == "10001:10001"
        and "ALL" in worker["linuxParameters"]["capabilities"]["drop"]
        and not worker.get("privileged")
        and worker["logConfiguration"]["logDriver"] == "awslogs"
        and task["networkMode"] == "awsvpc"
        and task["requiresCompatibilities"] == ["FARGATE"]
        and task["cpu"] == "256"
        and task["memory"] == "512",
        "Unexpected task configuration",
    )
    worker["image"] = image
    # The phase 7 bootstrap lacks a probe. Add one only to the new image, never overwrite an existing one.
    if "healthCheck" not in worker:
        require("ENABLE_LIVENESS" not in env, "Review nonstandard probe configuration")
        worker["environment"].append({"name": "ENABLE_LIVENESS", "value": "true"})
        worker["healthCheck"] = {
            "command": ["CMD", "python", "-m", "worker.health"],
            "interval": 30,
            "timeout": 5,
            "retries": 3,
            "startPeriod": 60,
        }
    return task


def manifest(ecr, sha, config_digest):
    response = ecr.batch_get_image(repositoryName=SERVICE, imageIds=[{"imageTag": sha}])
    if response["failures"]:
        require(
            len(response["failures"]) == 1 and response["failures"][0]["failureCode"] == "ImageNotFound",
            "Cannot check ECR tag",
        )
        return None
    (image,) = response["images"]
    identity = image["imageId"]
    require(
        identity["imageTag"] == sha
        and re.fullmatch(DIGEST, identity["imageDigest"])
        and json.loads(image["imageManifest"])["config"]["digest"] == config_digest,
        "Immutable ECR tag does not match the scanned image",
    )
    return identity["imageDigest"]


def publish(ecr, repo, sha, config_digest):
    local = "pixelflow-worker:" + sha
    require(inspect_image(local, sha) == config_digest, "Scanned image changed")
    (settings,) = ecr.describe_repositories(repositoryNames=[SERVICE])["repositories"]
    require(
        settings["repositoryUri"] == repo
        and settings["imageTagMutability"] == "IMMUTABLE"
        and settings["imageScanningConfiguration"]["scanOnPush"],
        "Unexpected ECR configuration",
    )
    digest = manifest(ecr, sha, config_digest)
    if digest is None:
        registry = repo.split("/")[0]
        (auth,) = ecr.get_authorization_token()["authorizationData"]
        require(auth["proxyEndpoint"] == "https://" + registry, "Unexpected registry")
        password = base64.b64decode(auth["authorizationToken"]).split(b":", 1)[1]
        with tempfile.TemporaryDirectory() as tmp:
            docker = ["docker", "--config", tmp]
            subprocess.run(
                [*docker, "login", "--username", "AWS", "--password-stdin", registry],
                input=password,
                check=True,
                stdout=subprocess.DEVNULL,
            )
            subprocess.run([*docker, "tag", local, repo + ":" + sha], check=True)
            subprocess.run([*docker, "push", repo + ":" + sha], check=True, stdout=subprocess.DEVNULL)
        digest = manifest(ecr, sha, config_digest)
        require(digest, "Missing image after push")
    report(f"Commit `{sha}` · immutable ECR manifest `{digest}`")
    return repo + "@" + digest


def service(ecs):
    result = ecs.describe_services(cluster=CLUSTER, services=[SERVICE])
    require(not result["failures"], "Cannot describe the worker")
    (s,) = result["services"]
    cfg = s["deploymentConfiguration"]
    breaker = cfg["deploymentCircuitBreaker"]
    require(
        s["status"] == "ACTIVE"
        and s["desiredCount"] > 0
        and s["deploymentController"]["type"] == "ECS"
        and cfg.get("strategy", "ROLLING") == "ROLLING"
        and cfg["minimumHealthyPercent"] == 100
        and cfg["maximumPercent"] == 200
        and breaker["enable"]
        and breaker["rollback"],
        "Need an active, nonzero rolling service with rollback",
    )
    return s


def verify(ecs, task, timeout=600):
    arn = task["taskDefinitionArn"]
    (worker,) = task["containerDefinitions"]
    digest = worker["image"].split("@")[1]
    deadline = time.monotonic() + timeout
    while True:
        s = service(ecs)
        require(s["taskDefinition"] == arn, "ECS rolled back or another release took over")
        deployments = s["deployments"]
        (primary,) = [d for d in deployments if d["status"] == "PRIMARY"]
        require(primary["taskDefinition"] == arn and primary["rolloutState"] != "FAILED", "Rollout failed")
        count = s["desiredCount"]
        if (
            len(deployments) == 1
            and primary["rolloutState"] == "COMPLETED"
            and s["runningCount"] == count
            and s["pendingCount"] == 0
        ):
            ids = ecs.list_tasks(cluster=CLUSTER, serviceName=SERVICE, desiredStatus="RUNNING")
            if len(ids["taskArns"]) == count and not ids.get("nextToken"):
                response = ecs.describe_tasks(cluster=CLUSTER, tasks=ids["taskArns"])
                tasks = response["tasks"]
                if not response["failures"] and len(tasks) == count:
                    for t in tasks:
                        (c,) = [c for c in t["containers"] if c["name"] == "worker"]
                        require(
                            t["taskDefinitionArn"] == arn
                            and t["lastStatus"] == c["lastStatus"] == "RUNNING"
                            and c["imageDigest"] == digest,
                            "Running revision or digest mismatch",
                        )
                        if "healthCheck" in worker:
                            require(t["healthStatus"] == c["healthStatus"] == "HEALTHY", "Worker unhealthy")
                    status = (
                        "healthy" if "healthCheck" in worker else "running (legacy revision lacks a probe)"
                    )
                    report(f"Revision {task['revision']} · {count}/{count} {status} · `{digest}`")
                    return
        require(time.monotonic() < deadline, "Deployment timed out")
        time.sleep(10)


def update(ecs, arn):
    ecs.update_service(cluster=CLUSTER, service=SERVICE, taskDefinition=arn)


def roll(ecs, previous, candidate):
    old, new = (t["taskDefinitionArn"] for t in (previous, candidate))
    require(service(ecs)["taskDefinition"] == old, "Current revision changed during build")
    report(f"Rolling from revision {previous['revision']} to {candidate['revision']}")
    try:
        update(ecs, new)
        verify(ecs, candidate)
    except Exception:
        report("Release failed. Checking rollback.")
        current = service(ecs)["taskDefinition"]
        require(current in (old, new), "Concurrent revision detected. Manual recovery required")
        if current == new:
            update(ecs, old)
        verify(ecs, previous)
        report("Previous revision verified. Release remains failed.")
        raise


def main():
    sha = os.environ["GITHUB_SHA"]
    account = os.environ["TARGET_ACCOUNT"]
    require(
        os.environ["GITHUB_REF"] == "refs/heads/main"
        and os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch"
        and os.environ["GITHUB_REPOSITORY"] == "SyedAsad108/PixelFlow"
        and re.fullmatch("[a-f0-9]{40}", sha)
        and re.fullmatch("[0-9]{12}", account),
        "Invalid target",
    )

    def client(name):
        return boto3.client(
            name,
            region_name=REGION,
            config=Config(connect_timeout=5, read_timeout=15, retries={"total_max_attempts": 3}),
        )

    require(client("sts").get_caller_identity()["Account"] == account, "Wrong AWS account")
    ecs = client("ecs")
    s = service(ecs)
    doc = ecs.describe_task_definition(taskDefinition=s["taskDefinition"], include=["TAGS"])
    old = doc["taskDefinition"]
    repo = f"{account}.dkr.ecr.{REGION}.amazonaws.com/{SERVICE}"
    iam = f"arn:aws:iam::{account}:role/{SERVICE}"
    require(
        old["taskRoleArn"] == iam + "-task"
        and old["executionRoleArn"] == iam + "-execution"
        and re.fullmatch(re.escape(repo) + "@" + DIGEST, old["containerDefinitions"][0]["image"]),
        "Unexpected worker roles or image",
    )
    revision(doc, old["containerDefinitions"][0]["image"])
    verify(ecs, old, timeout=0)
    image = publish(client("ecr"), repo, sha, os.environ["SCANNED_DIGEST"])
    if old["containerDefinitions"][0]["image"] == image:
        report("Already running this image")
        return
    request = revision(doc, image)
    new = ecs.register_task_definition(**request)["taskDefinition"]
    require(
        new["status"] == "ACTIVE" and new["containerDefinitions"][0]["image"] == image,
        "Unexpected registered revision",
    )
    verify(ecs, old, timeout=0)
    roll(ecs, old, new)


if __name__ == "__main__":
    main()
