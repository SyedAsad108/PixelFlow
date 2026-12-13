"""Offline release contract. No AWS clients or remote requests."""

from copy import deepcopy
import json
from unittest.mock import Mock, call

import pytest
import yaml
from botocore.session import get_session
from botocore.validate import validate_parameters

from scripts import release_worker as r

SHA = "a" * 40
CONFIG = "sha256:" + "c" * 64
DIGEST = "sha256:" + "b" * 64
IMAGE = "repo@" + DIGEST
OLD = {
    "taskDefinitionArn": "worker:2",
    "revision": 2,
    "family": r.SERVICE,
    "status": "ACTIVE",
    "taskRoleArn": "task",
    "executionRoleArn": "execution",
    "networkMode": "awsvpc",
    "cpu": "256",
    "memory": "512",
    "requiresCompatibilities": ["FARGATE"],
    "containerDefinitions": [
        {
            "name": "worker",
            "essential": True,
            "image": "repo@sha256:" + "1" * 64,
            "readonlyRootFilesystem": True,
            "user": "10001:10001",
            "stopTimeout": 90,
            "logConfiguration": {"logDriver": "awslogs", "options": {"awslogs-region": r.REGION}},
            "linuxParameters": {"capabilities": {"drop": ["ALL"]}},
            "environment": [
                {"name": "MAX_IMAGE_BYTES", "value": "10485760"},
                {"name": "KEEP", "value": "yes"},
            ],
        }
    ],
}
DOC = {"taskDefinition": OLD, "tags": [{"key": "Project", "value": "PixelFlow"}]}
NEW = dict(r.revision(DOC, IMAGE), taskDefinitionArn="worker:3", revision=3, status="ACTIVE")


def test_registration_preserves_runtime_and_tags():
    source = deepcopy(DOC)
    payload = r.revision(source, IMAGE)
    assert source == DOC
    model = get_session().get_service_model("ecs").operation_model("RegisterTaskDefinition")
    validate_parameters(payload, model.input_shape)
    assert payload["tags"] == DOC["tags"]
    (worker,) = payload["containerDefinitions"]
    assert worker.pop("healthCheck")["command"] == ["CMD", "python", "-m", "worker.health"]
    assert worker["environment"].pop() == {"name": "ENABLE_LIVENESS", "value": "true"}
    assert worker["image"] == IMAGE
    worker["image"] = OLD["containerDefinitions"][0]["image"]
    assert payload["containerDefinitions"] == OLD["containerDefinitions"]
    for field in ("cpu", "memory", "executionRoleArn", "taskRoleArn", "networkMode"):
        assert payload[field] == OLD[field]


def test_existing_healthcheck_is_preserved():
    source = deepcopy(NEW)
    source["containerDefinitions"][0]["healthCheck"]["interval"] = 45
    result = r.revision({"taskDefinition": source}, IMAGE)
    assert result["containerDefinitions"] == source["containerDefinitions"]


@pytest.mark.parametrize("value", ["26214400", "", "0"])
def test_refuse_byte_limit_change(value):
    doc = deepcopy(DOC)
    doc["taskDefinition"]["containerDefinitions"][0]["environment"][0]["value"] = value
    with pytest.raises(RuntimeError, match="limit"):
        r.revision(doc, IMAGE)


def test_ecr_commit_must_match_scanned_config():
    ecr = Mock()
    ecr.batch_get_image.return_value = {
        "failures": [],
        "images": [
            {
                "imageId": {"imageTag": SHA, "imageDigest": DIGEST},
                "imageManifest": json.dumps({"config": {"digest": CONFIG}}),
            }
        ],
    }
    assert r.manifest(ecr, SHA, CONFIG) == DIGEST
    with pytest.raises(RuntimeError, match="Immutable"):
        r.manifest(ecr, SHA, DIGEST)
    with pytest.raises(RuntimeError, match="Immutable"):
        r.manifest(ecr, "d" * 40, CONFIG)


def state(task):
    arn = task["taskDefinitionArn"]
    return {
        "failures": [],
        "services": [
            {
                "status": "ACTIVE",
                "taskDefinition": arn,
                "desiredCount": 1,
                "runningCount": 1,
                "pendingCount": 0,
                "deploymentController": {"type": "ECS"},
                "deploymentConfiguration": {
                    "minimumHealthyPercent": 100,
                    "maximumPercent": 200,
                    "deploymentCircuitBreaker": {"enable": True, "rollback": True},
                },
                "deployments": [{"status": "PRIMARY", "taskDefinition": arn, "rolloutState": "COMPLETED"}],
            }
        ],
    }


def running(task):
    return {
        "failures": [],
        "tasks": [
            {
                "taskDefinitionArn": task["taskDefinitionArn"],
                "lastStatus": "RUNNING",
                "healthStatus": "HEALTHY",
                "containers": [
                    {
                        "name": "worker",
                        "lastStatus": "RUNNING",
                        "healthStatus": "HEALTHY",
                        "imageDigest": task["containerDefinitions"][0]["image"].split("@")[1],
                    }
                ],
            }
        ],
    }


@pytest.fixture
def ecs():
    client = Mock()
    client.list_tasks.return_value = {"taskArns": ["t"]}
    client.describe_tasks.return_value = running(NEW)
    client.describe_services.return_value = state(NEW)
    return client


def change(task):
    return call(cluster=r.CLUSTER, service=r.SERVICE, taskDefinition=task["taskDefinitionArn"])


def test_roll_calls_update_with_revision_only(ecs):
    ecs.describe_services.side_effect = [state(OLD), state(NEW)]
    r.roll(ecs, OLD, NEW)
    assert ecs.update_service.call_args_list == [change(NEW)]


def test_idle_service_rejected(ecs):
    ecs.describe_services.return_value["services"][0]["desiredCount"] = 0
    with pytest.raises(RuntimeError, match="nonzero"):
        r.roll(ecs, OLD, NEW)
    ecs.update_service.assert_not_called()


@pytest.mark.parametrize(
    "field,value", [("imageDigest", "wrong"), ("healthStatus", "UNKNOWN"), ("lastStatus", "STOPPED")]
)
def test_verification_failure_restores_previous_and_fails(ecs, field, value):
    bad = running(NEW)
    bad["tasks"][0]["containers"][0][field] = value
    ecs.describe_services.side_effect = [state(OLD), state(NEW), state(NEW), state(OLD)]
    ecs.describe_tasks.side_effect = [bad, running(OLD)]
    with pytest.raises(RuntimeError):
        r.roll(ecs, OLD, NEW)
    assert ecs.update_service.call_args_list == [change(NEW), change(OLD)]
    assert ecs.describe_tasks.call_count == 2


def test_circuit_breaker_does_not_look_like_success(ecs):
    ecs.describe_services.return_value = state(OLD)
    ecs.describe_tasks.return_value = running(OLD)
    with pytest.raises(RuntimeError, match="rolled back"):
        r.roll(ecs, OLD, NEW)
    assert ecs.update_service.call_args_list == [change(NEW)]
    ecs.describe_tasks.assert_called_once()


def test_concurrent_deploy_is_never_overwritten(ecs):
    third = state(dict(OLD, taskDefinitionArn="worker:4"))
    ecs.describe_services.side_effect = [state(OLD), third, third]
    with pytest.raises(RuntimeError, match="Concurrent"):
        r.roll(ecs, OLD, NEW)
    assert ecs.update_service.call_args_list == [change(NEW)]


def test_missing_task_times_out(ecs):
    ecs.list_tasks.return_value = {"taskArns": []}
    with pytest.raises(RuntimeError, match="timed out"):
        r.verify(ecs, NEW, timeout=0)


def test_workflow_boundary():
    from pathlib import Path

    directory = Path(__file__).resolve().parents[2] / ".github/workflows"
    ci = (directory / "ci.yml").read_text()
    assert "id-token" not in ci and "secrets." not in ci and "pull_request_target" not in ci
    deploy = yaml.load((directory / "deploy.yml").read_text(), Loader=yaml.BaseLoader)
    assert list(deploy["on"]) == ["workflow_dispatch"]
    assert deploy["jobs"]["deploy"]["environment"] == "worker-production"
    assert deploy["jobs"]["deploy"]["needs"] == "checks"
    for name, job in deploy["jobs"].items():
        if name != "deploy":
            assert "id-token" not in job.get("permissions", {})
