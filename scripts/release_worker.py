"""Explicit, supervised release only. No capacity, networking or infrastructure changes."""

import base64
import copy
import json
import os
import re
import subprocess
import tempfile
import time
from typing import Any

import boto3
from botocore.config import Config

from scripts.check_image import inspect_image, report

REGION = "ap-south-1"
CLUSTER = "pixelflow-dev"
SERVICE = CLUSTER + "-worker"
DIGEST = r"sha256:[a-f0-9]{64}"
PROBE = {
    "command": ["CMD", "python", "-m", "worker.health"],
    "interval": 30,
    "timeout": 5,
    "retries": 3,
    "startPeriod": 60,
}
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
        len(env) == len(worker["environment"])
        and env.get("MAX_IMAGE_BYTES") in {"10485760", "26214400"}
        and env.get("MAX_IMAGE_PIXELS") == "16000000",
        "Unexpected worker byte or pixel limit",
    )
    require(
        worker["name"] == "worker"
        and worker["essential"]
        and worker["readonlyRootFilesystem"]
        and worker["user"] == "10001:10001"
        and worker["stopTimeout"] == 90
        and not worker.get("command")
        and not worker.get("entryPoint")
        and not worker["linuxParameters"]["capabilities"].get("add")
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
    worker["healthCheck"] = copy.deepcopy(PROBE)
    if "ENABLE_LIVENESS" not in env:
        worker["environment"].append({"name": "ENABLE_LIVENESS", "value": "true"})
    for entry in worker["environment"]:
        if entry["name"] == "MAX_IMAGE_BYTES":
            entry["value"] = "26214400"
        if entry["name"] == "ENABLE_LIVENESS":
            entry["value"] = "true"
    return task


def same_registration(expected, document):
    """Ignore ECS ordering for tags and environment only. Compare every registerable field."""

    def normalized(task):
        item = copy.deepcopy(task)
        item["tags"].sort(key=lambda tag: tag["key"])
        item["containerDefinitions"][0]["environment"].sort(key=lambda entry: entry["name"])
        return item

    actual = document["taskDefinition"]
    (worker,) = actual["containerDefinitions"]
    env = {e["name"]: e["value"] for e in worker["environment"]}
    require(env["MAX_IMAGE_BYTES"] == "26214400", "Registered revision lost the 25 MiB limit")
    # Check the raw response before revision() could repair a missing probe.
    require(
        env.get("ENABLE_LIVENESS") == "true" and worker.get("healthCheck") == PROBE,
        "Registered revision has a missing or altered health check",
    )
    require(
        normalized(revision(document, worker["image"])) == normalized(expected),
        "Revision differs from approved configuration",
    )


def manifest(ecr, sha, config_digest):
    response = ecr.batch_get_image(repositoryName=SERVICE, imageIds=[{"imageTag": sha}])
    if response.get("failures"):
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
    report(f"Commit `{sha}` - immutable ECR manifest `{digest}`")
    return repo + "@" + digest


def service(ecs, *, allow_idle=False):
    result = ecs.describe_services(cluster=CLUSTER, services=[SERVICE])
    require(not result["failures"], "Cannot describe the worker")
    (s,) = result["services"]
    cfg = s["deploymentConfiguration"]
    breaker = cfg["deploymentCircuitBreaker"]
    require(
        s["status"] == "ACTIVE"
        and (s["desiredCount"] == 1 or (allow_idle and s["desiredCount"] == 0))
        and s["deploymentController"]["type"] == "ECS"
        and cfg.get("strategy", "ROLLING") == "ROLLING"
        and cfg["minimumHealthyPercent"] == 100
        and cfg["maximumPercent"] == 200
        and breaker["enable"]
        and breaker["rollback"],
        "Need an active, nonzero rolling service with rollback",
    )
    return s


def verify_runtime(logs, tasks):
    """Verify events from the exact running tasks without printing arbitrary log payloads."""
    for task in tasks:
        task_id = task["taskArn"].rsplit("/", 1)[1]
        deadline = time.monotonic() + 90
        while True:
            try:
                events = logs.get_log_events(
                    logGroupName="/ecs/" + SERVICE,
                    logStreamName="ecs/worker/" + task_id,
                    startFromHead=True,
                    limit=100,
                )["events"]
            except logs.exceptions.ResourceNotFoundException:
                events = []
            for event in events:
                try:
                    row = json.loads(event["message"])
                except (ValueError, TypeError):
                    continue
                if isinstance(row, dict) and row.get("event") == "worker_started":
                    require(
                        (row.get("maxImageBytes"), row.get("maxImagePixels")) == (26214400, 16000000),
                        "Runtime limits mismatch",
                    )
                    report("Worker startup verified - 26214400 bytes - 16000000 pixels")
                    break
            else:
                require(time.monotonic() < deadline, "Missing runtime evidence")
                time.sleep(5)
                continue
            break


def primary_deployment(s):
    (primary,) = [d for d in s["deployments"] if d["status"] == "PRIMARY"]
    require(primary["taskDefinition"] == s["taskDefinition"] and primary["id"], "Inconsistent ECS primary")
    return primary


def verify(ecs, task, timeout=600, logs=None, *, deployment_id=None, baseline=None, retiring_id=None):
    arn = task["taskDefinitionArn"]
    (worker,) = task["containerDefinitions"]
    digest = worker["image"].split("@")[1]
    deadline = time.monotonic() + timeout
    while True:
        s = service(ecs)
        primary = primary_deployment(s)
        # A completed deployment from before UpdateService can remain visible for several reads.
        cached = (
            baseline and primary["id"] == baseline["id"] and primary["updatedAt"] <= baseline["updatedAt"]
        )
        if cached or primary["id"] == retiring_id:
            require(time.monotonic() < deadline, "Deployment change not observed before timeout")
            time.sleep(5)
            continue
        require(s["taskDefinition"] == arn, "ECS rolled back or another release took over")
        require(deployment_id is None or primary["id"] == deployment_id, "Concurrent deployment detected")
        deployments = s["deployments"]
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
                    if logs is not None and any(
                        e["name"] == "MAX_IMAGE_BYTES" and e["value"] == "26214400"
                        for e in worker["environment"]
                    ):
                        verify_runtime(logs, tasks)
                    status = "healthy" if "healthCheck" in worker else "running (no ECS health probe)"
                    report(f"Revision {task['revision']} - {count}/{count} {status} - `{digest}`")
                    return [t.get("taskArn") for t in tasks]
        require(time.monotonic() < deadline, "Deployment timed out")
        time.sleep(10)


def update(ecs, arn):
    result = ecs.update_service(cluster=CLUSTER, service=SERVICE, taskDefinition=arn)
    primary = primary_deployment(result["service"])
    require(primary["taskDefinition"] == arn, "Update did not identify the requested deployment")
    return primary["id"]


def recovery_target(ecs, baseline, new, deployment_id):
    """Only reverse our own deployment. Never mistake a cached baseline for a rollback."""
    deadline = time.monotonic() + 120
    while True:
        current = primary_deployment(service(ecs))
        if current["id"] == baseline["id"]:
            require(current["taskDefinition"] == baseline["taskDefinition"], "Baseline revision changed")
            if current["updatedAt"] > baseline["updatedAt"]:
                # The circuit breaker reactivated the baseline. Check it to completion.
                return current["id"]
        else:
            require(
                current["taskDefinition"] == new and current["id"] == deployment_id,
                "Concurrent revision detected. Manual recovery required",
            )
            return update(ecs, baseline["taskDefinition"])
        require(time.monotonic() < deadline, "Only stale baseline reads during rollback")
        time.sleep(5)


def write_release_report(path, payload):
    if not path:
        return
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)


def roll(
    ecs,
    previous,
    candidate,
    *,
    logs=None,
    rehearse=False,
    rehearse_functional=False,
    smoke_fn=None,
    report_path="",
):
    old, new = (t["taskDefinitionArn"] for t in (previous, candidate))
    before = service(ecs)
    baseline = primary_deployment(before)
    require(
        old != new
        and baseline["taskDefinition"] == old
        and baseline["rolloutState"] == "COMPLETED"
        and len(before["deployments"]) == 1,
        "Current revision changed, duplicate or still deploying",
    )
    started_at = time.time()
    report(f"Rolling from revision {previous['revision']} to {candidate['revision']}")
    deployment_id = None
    smoke_result = None
    rollback_status = "not_needed"
    try:
        deployment_id = update(ecs, new)
        report(f"Candidate deployment `{deployment_id}`")
        ids = verify(ecs, candidate, logs=logs, deployment_id=deployment_id, baseline=baseline)
        if logs is not None:
            # Detect early replacement after the first healthy observation.
            time.sleep(30)
            observed = verify(ecs, candidate, timeout=0, logs=logs, deployment_id=deployment_id)
            require(ids == observed, "Worker replaced during observation")
        if smoke_fn is not None:
            smoke_result = smoke_fn()
        require(not rehearse, "Controlled verifier failure after a successful rollout")
        require(not rehearse_functional, "Controlled functional smoke failure after healthy startup")
    except Exception:
        rollback_status = "triggered"
        report("Release failed. Checking rollback.")
        try:
            restored = recovery_target(ecs, baseline, new, deployment_id)
            if logs is not None:
                active = ecs.describe_task_definition(taskDefinition=old)["taskDefinition"]
                require(
                    active == previous and active["status"] == "ACTIVE",
                    "Rollback revision changed or inactive",
                )
            verify(
                ecs, previous, logs=logs, deployment_id=restored, baseline=baseline, retiring_id=deployment_id
            )
            if smoke_fn is not None:
                smoke_fn()
            rollback_status = "restored_and_verified"
        except Exception:
            rollback_status = "failed"
            report("ROLLBACK UNVERIFIED - stop releases and inspect ECS immediately")
            write_release_report(
                report_path,
                {
                    "commit_sha": os.environ.get("GITHUB_SHA", ""),
                    "workflow_run_id": os.environ.get("GITHUB_RUN_ID", ""),
                    "image_digest": candidate["containerDefinitions"][0]["image"].split("@")[-1],
                    "previous_revision": str(previous["revision"]),
                    "new_revision": str(candidate["revision"]),
                    "environment": os.environ.get("RELEASE_ENVIRONMENT", "dev"),
                    "start_time": started_at,
                    "end_time": time.time(),
                    "duration": round(time.time() - started_at, 3),
                    "smoke_results": smoke_result,
                    "rollback_status": rollback_status,
                },
            )
            raise
        report("Previous revision verified. Release remains failed.")
        write_release_report(
            report_path,
            {
                "commit_sha": os.environ.get("GITHUB_SHA", ""),
                "workflow_run_id": os.environ.get("GITHUB_RUN_ID", ""),
                "image_digest": candidate["containerDefinitions"][0]["image"].split("@")[-1],
                "previous_revision": str(previous["revision"]),
                "new_revision": str(candidate["revision"]),
                "environment": os.environ.get("RELEASE_ENVIRONMENT", "dev"),
                "start_time": started_at,
                "end_time": time.time(),
                "duration": round(time.time() - started_at, 3),
                "smoke_results": smoke_result,
                "rollback_status": rollback_status,
            },
        )
        raise
    write_release_report(
        report_path,
        {
            "commit_sha": os.environ.get("GITHUB_SHA", ""),
            "workflow_run_id": os.environ.get("GITHUB_RUN_ID", ""),
            "image_digest": candidate["containerDefinitions"][0]["image"].split("@")[-1],
            "previous_revision": str(previous["revision"]),
            "new_revision": str(candidate["revision"]),
            "environment": os.environ.get("RELEASE_ENVIRONMENT", "dev"),
            "start_time": started_at,
            "end_time": time.time(),
            "duration": round(time.time() - started_at, 3),
            "smoke_results": smoke_result,
            "rollback_status": rollback_status,
        },
    )


def execute(operation, client, account, sha, inputs):
    repo = f"{account}.dkr.ecr.{REGION}.amazonaws.com/{SERVICE}"
    require(operation in ("publish", "register", "deploy", "rehearse"), "Invalid release operation")
    ecr = client("ecr")
    if operation == "publish":
        publish(ecr, repo, sha, inputs["SCANNED_DIGEST"])
        return
    digest, config = inputs["APPROVED_MANIFEST"], inputs["APPROVED_CONFIG"]
    require(
        re.fullmatch(DIGEST, digest)
        and re.fullmatch(DIGEST, config)
        and manifest(ecr, sha, config) == digest,
        "Approved manifest or config mismatch",
    )
    image = repo + "@" + digest
    ecs = client("ecs")
    family = f"arn:aws:ecs:{REGION}:{account}:task-definition/{SERVICE}:"

    def definition(number):
        require(re.fullmatch("[1-9][0-9]*", number), "Expected a positive revision number")
        arn = family + number
        doc = ecs.describe_task_definition(taskDefinition=arn, include=["TAGS"])
        require(doc["taskDefinition"]["taskDefinitionArn"] == arn, "Unexpected definition")
        return doc

    doc = definition(inputs["PREVIOUS"])
    old = doc["taskDefinition"]
    iam = f"arn:aws:iam::{account}:role/{SERVICE}"
    require(
        old["taskRoleArn"] == iam + "-task"
        and old["executionRoleArn"] == iam + "-execution"
        and re.fullmatch(re.escape(repo) + "@" + DIGEST, old["containerDefinitions"][0]["image"]),
        "Unexpected worker roles or image",
    )
    require(
        service(ecs, allow_idle=operation == "register")["taskDefinition"] == old["taskDefinitionArn"],
        "Expected service revision changed",
    )
    payload = revision(doc, image)
    if operation == "register":
        new = ecs.register_task_definition(**payload)["taskDefinition"]
        report(f"Registered revision {new['revision']} - `{digest}`")
        same_registration(payload, definition(str(new["revision"])))
        report("All registered settings verified - 26214400 bytes - no service update")
        return
    candidate = definition(inputs["CANDIDATE"])
    same_registration(payload, candidate)
    logs = client("logs")
    if operation == "rehearse":
        require(
            any(
                e["name"] == "MAX_IMAGE_BYTES" and e["value"] == "26214400"
                for e in old["containerDefinitions"][0]["environment"]
            ),
            "Rehearsal requires an already proven 25 MiB baseline",
        )
    # A running task can outlive its registry image. Require the previous manifest to still exist.
    rollback_digest = old["containerDefinitions"][0]["image"].split("@")[1]
    rollback_image = ecr.batch_get_image(repositoryName=SERVICE, imageIds=[{"imageDigest": rollback_digest}])
    require(
        not rollback_image.get("failures")
        and len(rollback_image["images"]) == 1
        and rollback_image["images"][0]["imageId"]["imageDigest"] == rollback_digest,
        "Rollback image is unavailable in ECR",
    )
    verify(ecs, old, timeout=0, logs=logs)
    smoke_cmd = inputs.get("FUNCTIONAL_SMOKE_CMD", "").strip()
    extra: dict[str, Any] = {}
    if smoke_cmd:
        extra["smoke_fn"] = lambda: subprocess.check_output(smoke_cmd, shell=True, text=True).strip()
    if inputs.get("REHEARSE_FUNCTIONAL") == "true":
        extra["rehearse_functional"] = True
    if inputs.get("RELEASE_REPORT_PATH"):
        extra["report_path"] = inputs["RELEASE_REPORT_PATH"]
    roll(ecs, old, candidate["taskDefinition"], logs=logs, rehearse=operation == "rehearse", **extra)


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
    execute(os.environ["OPERATION"], client, account, sha, os.environ)


if __name__ == "__main__":
    main()
