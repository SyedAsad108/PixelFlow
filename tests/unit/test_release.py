"""Offline release contract. No AWS clients or remote requests."""

from copy import deepcopy
import json
import os
from pathlib import Path
import re
import subprocess
from typing import Any
from unittest.mock import Mock, call

import pytest
import yaml  # type: ignore[import-untyped]
from botocore.session import get_session
from botocore.validate import validate_parameters

from scripts import release_worker as r
from scripts.session_policy import session_policy

SHA = "a" * 40
CONFIG = "sha256:" + "c" * 64
DIGEST = "sha256:" + "b" * 64
IMAGE = "repo@" + DIGEST
OLD: dict[str, Any] = {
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
                {"name": "MAX_IMAGE_PIXELS", "value": "16000000"},
                {"name": "KEEP", "value": "yes"},
            ],
        }
    ],
}
DOC: dict[str, Any] = {"taskDefinition": OLD, "tags": [{"key": "Project", "value": "PixelFlow"}]}
NEW: dict[str, Any] = dict(r.revision(DOC, IMAGE), taskDefinitionArn="worker:3", revision=3, status="ACTIVE")


def test_registration_preserves_runtime_and_tags():
    source = deepcopy(DOC)
    payload = r.revision(source, IMAGE)
    assert source == DOC
    model = get_session().get_service_model("ecs").operation_model("RegisterTaskDefinition")
    validate_parameters(payload, model.input_shape)
    assert payload["tags"] == DOC["tags"]
    (worker,) = payload["containerDefinitions"]
    assert worker.pop("healthCheck") == r.PROBE
    assert worker["environment"].pop() == {"name": "ENABLE_LIVENESS", "value": "true"}
    assert worker["environment"][0]["value"] == "26214400"
    worker["environment"][0]["value"] = "10485760"
    assert worker["image"] == IMAGE
    worker["image"] = OLD["containerDefinitions"][0]["image"]
    assert payload["containerDefinitions"] == OLD["containerDefinitions"]
    for field in ("cpu", "memory", "executionRoleArn", "taskRoleArn", "networkMode"):
        assert payload[field] == OLD[field]


def test_existing_healthcheck_is_upgraded():
    source = deepcopy(NEW)
    source["containerDefinitions"][0]["healthCheck"] = {"interval": 45, "command": ["CMD", "probe"]}
    result = r.revision({"taskDefinition": source}, IMAGE)
    assert result["containerDefinitions"] == NEW["containerDefinitions"]


@pytest.mark.parametrize("field", ["missing", "command", "disabled", "duplicate", "role", "root", "write"])
def test_candidate_must_have_real_probe_and_safe_configuration(field):
    candidate = deepcopy(NEW)
    worker = candidate["containerDefinitions"][0]
    if field == "missing":
        del worker["healthCheck"]
    elif field == "command":
        worker["healthCheck"]["command"] = ["CMD", "true"]
    elif field == "disabled":
        worker["environment"][-1]["value"] = "false"
    elif field == "duplicate":
        worker["environment"].append(worker["environment"][-1])
    elif field == "role":
        candidate["taskRoleArn"] = "different"
    elif field == "root":
        worker["user"] = "0"
    else:
        worker["readonlyRootFilesystem"] = False
    with pytest.raises(RuntimeError):
        r.same_registration(r.revision(DOC, IMAGE), {"taskDefinition": candidate, "tags": DOC["tags"]})


@pytest.mark.parametrize("value", ["31457280", "", "0"])
def test_refuse_unexpected_limit(value):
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


def state(task, *, updated=1, deployment=None):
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
                "deployments": [
                    {
                        "status": "PRIMARY",
                        "taskDefinition": arn,
                        "rolloutState": "COMPLETED",
                        "id": deployment or "deployment-" + arn,
                        "updatedAt": updated,
                    }
                ],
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

    def accepted(*, cluster, service, taskDefinition):
        return {"service": state({"taskDefinitionArn": taskDefinition})["services"][0]}

    client.update_service.side_effect = accepted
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
    checked = deepcopy(NEW)
    checked["containerDefinitions"][0]["healthCheck"] = {"command": ["CMD", "probe"]}
    bad = running(checked)
    bad["tasks"][0]["containers"][0][field] = value
    ecs.describe_services.side_effect = [state(OLD), state(NEW), state(NEW), state(OLD, updated=2)]
    ecs.describe_tasks.side_effect = [bad, running(OLD)]
    with pytest.raises(RuntimeError):
        r.roll(ecs, OLD, checked)
    assert ecs.update_service.call_args_list == [change(NEW), change(OLD)]
    assert ecs.describe_tasks.call_count == 2


def test_circuit_breaker_does_not_look_like_success(ecs):
    ecs.describe_services.side_effect = [state(OLD)] + [state(OLD, updated=2)] * 3
    ecs.describe_tasks.return_value = running(OLD)
    with pytest.raises(RuntimeError, match="rolled back"):
        r.roll(ecs, OLD, NEW)
    assert ecs.update_service.call_args_list == [change(NEW)]
    ecs.describe_tasks.assert_called_once()


def test_old_completed_reads_after_update_are_not_rollback(ecs, monkeypatch):
    monkeypatch.setattr(r.time, "sleep", lambda _: None)
    ecs.describe_services.side_effect = [state(OLD)] * 4 + [state(NEW)]
    r.roll(ecs, OLD, NEW)
    assert ecs.update_service.call_args_list == [change(NEW)]
    assert ecs.describe_services.call_count == 5


def test_stale_baseline_forever_never_confirms_rollback(ecs, monkeypatch, capsys):
    ticks = iter([0, 601, 602, 723])
    monkeypatch.setattr(r.time, "monotonic", lambda: next(ticks))
    ecs.describe_services.return_value = state(OLD)
    with pytest.raises(RuntimeError, match="Only stale"):
        r.roll(ecs, OLD, NEW)
    output = capsys.readouterr().out
    assert "ROLLBACK UNVERIFIED" in output and "Previous revision verified" not in output
    ecs.describe_tasks.assert_not_called()


def test_stale_reads_during_failed_rollout_and_restoration(ecs, monkeypatch, capsys):
    monkeypatch.setattr(r.time, "sleep", lambda _: None)
    bad = running(NEW)
    bad["tasks"][0]["healthStatus"] = "UNHEALTHY"
    ecs.describe_tasks.side_effect = [bad, running(OLD)]
    restored = state(OLD, updated=3, deployment="replacement")
    ecs.update_service.side_effect = [{"service": s["services"][0]} for s in [state(NEW), restored]]
    ecs.describe_services.side_effect = [
        state(OLD),
        state(NEW),
        state(OLD),
        state(NEW),
        state(NEW),
        state(OLD),
        restored,
    ]
    with pytest.raises(RuntimeError, match="unhealthy"):
        r.roll(ecs, OLD, NEW)
    assert ecs.update_service.call_args_list == [change(NEW), change(OLD)]
    assert ecs.describe_services.call_count == 7
    assert "Previous revision verified" in capsys.readouterr().out


def test_concurrent_deployment_of_same_revision_is_not_overwritten(ecs):
    other = state(NEW, deployment="other")
    ecs.describe_services.side_effect = [state(OLD), other, other]
    with pytest.raises(RuntimeError, match="Concurrent"):
        r.roll(ecs, OLD, NEW)
    assert ecs.update_service.call_args_list == [change(NEW)]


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


ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github/workflows"
ACTION = ROOT / ".github/actions/worker-operation/action.yml"


def read_yaml(path):
    return yaml.load(path.read_text(encoding="utf8"), Loader=yaml.BaseLoader)


def test_workflow_boundary():
    ci = (WORKFLOWS / "ci.yml").read_text(encoding="utf8")
    assert "id-token" not in ci and "secrets." not in ci and "pull_request_target" not in ci
    deploy = read_yaml(WORKFLOWS / "deploy.yml")
    assert list(deploy["on"]) == ["workflow_dispatch"]
    jobs = deploy["jobs"]
    assert jobs["checks"]["needs"] == "authorize" and jobs["checks"]["uses"] == "./.github/workflows/ci.yml"
    assert set(jobs) == {"authorize", "checks", "publish", "register", "deploy"}
    terraform = (ROOT / "terraform/github.tf").read_text(encoding="utf8")
    (pin,) = re.findall(r'var.release_workflow_sha == "([0-9a-f]{40})"', terraform)
    tools = set()
    for stage in ("publish", "register", "deploy"):
        caller = jobs[stage]
        assert caller["needs"] == "checks"
        assert caller["uses"] == f"SyedAsad108/PixelFlow/.github/workflows/worker-{stage}.yml@{pin}"
        assert caller["secrets"] == {"WORKER_ACCOUNT_ID": "${{ secrets.WORKER_ACCOUNT_ID }}"}
        assert "with" not in caller
        workflow = read_yaml(WORKFLOWS / f"worker-{stage}.yml")
        assert list(workflow["on"]) == ["workflow_call"] and workflow["permissions"] == {}
        assert workflow["on"]["workflow_call"]["secrets"] == {"WORKER_ACCOUNT_ID": {"required": "true"}}
        job = workflow["jobs"][stage]
        assert job["environment"] == "worker-production" and job["permissions"]["id-token"] == "write"
        checkout, *_, action = job["steps"]
        assert re.fullmatch("[0-9a-f]{40}", checkout["with"]["ref"])
        tools.add(checkout["with"]["ref"])
        assert action["uses"] == "./.github/actions/worker-operation"
        assert action["with"]["stage"] == stage
        assert action["with"]["enabled"] == "${{ vars.WORKER_RELEASE_ENABLED }}"
        assert action["with"]["account"] == "${{ secrets.WORKER_ACCOUNT_ID }}"
        if stage == "publish":
            build = workflow["jobs"]["build"]
            assert job["needs"] == "build" and build["permissions"] == {"contents": "read"}
            assert "environment" not in build and "sha256sum --check" in job["steps"][2]["run"]
            assert build["steps"][0]["with"]["ref"] == checkout["with"]["ref"]
    assert len(tools) == 1
    assert "vars." not in ACTION.read_text(encoding="utf8")
    steps = read_yaml(ACTION)["runs"]["steps"]
    assert steps[-2]["with"]["role-to-assume"].endswith("role/pixelflow-dev-worker-${{ inputs.stage }}")
    assert steps[-2]["with"]["inline-session-policy"] == "${{ steps.scope.outputs.policy }}"


@pytest.mark.parametrize(
    "override,allowed",
    [
        ({}, True),
        ({"STAGE": "publish", "OPERATION": "publish"}, True),
        ({"STAGE": "register", "OPERATION": "register"}, True),
        ({"OPERATION": "rehearse"}, True),
        ({"OPERATION": "publish"}, False),
        ({"STAGE": "register"}, False),
        ({"ENABLED": "false"}, False),
        ({"PROTECTED": "false"}, False),
        ({"GITHUB_WORKFLOW_REF": "other"}, False),
        ({"GITHUB_EVENT_NAME": "push"}, False),
        ({"GITHUB_REF": "refs/heads/test"}, False),
        ({"APPROVED": "stale"}, False),
        ({"TIP": "moved"}, False),
        ({"CI_RESULT": "failure"}, False),
    ],
)
def test_dispatch_gate(override, allowed):
    repo = "SyedAsad108/PixelFlow"
    env = dict(
        os.environ,
        GITHUB_REPOSITORY=repo,
        GITHUB_REF="refs/heads/main",
        GITHUB_WORKFLOW_REF=f"{repo}/.github/workflows/deploy.yml@refs/heads/main",
        GITHUB_EVENT_NAME="workflow_dispatch",
        ENABLED="true",
        PROTECTED="true",
        APPROVED=SHA,
        GITHUB_SHA=SHA,
        TIP=SHA,
        CI_RESULT="success",
        STAGE="deploy",
        OPERATION="deploy",
    )
    env.update(override)
    stub = """
gh() { case "$2" in */commits/main) echo "$TIP" ;; */ci.yml/runs*) echo "$CI_RESULT" ;; *) exit 2 ;; esac; }
python() { echo gated; }
"""
    gate = read_yaml(ACTION)["runs"]["steps"][-3]["run"]
    bash = "C:/Program Files/Git/bin/bash.exe" if os.name == "nt" else "bash"
    result = subprocess.run([bash, "-eo", "pipefail", "-c", stub + gate], env=env, capture_output=True)
    assert (result.returncode == 0) == allowed
    assert (b"gated" in result.stdout) == allowed


@pytest.mark.parametrize("operation", ["publish", "register", "deploy", "rehearse"])
def test_session_stages_are_disjoint(operation):
    policy = json.loads(session_policy(operation, "123456789012", "2", "4"))
    actions = {a for rule in policy["Statement"] for a in rule["Action"]}
    assert ("ecr:PutImage" in actions) == (operation == "publish")
    assert ("ecs:RegisterTaskDefinition" in actions) == (operation == "register")
    assert ("iam:PassRole" in actions) == (operation != "publish")
    if "iam:PassRole" in actions:
        (rule,) = [s for s in policy["Statement"] if "iam:PassRole" in s["Action"]]
        assert rule["Condition"] == {"StringEquals": {"iam:PassedToService": "ecs-tasks.amazonaws.com"}}
        assert set(rule["Resource"]) == {
            "arn:aws:iam::123456789012:role/pixelflow-dev-worker-task",
            "arn:aws:iam::123456789012:role/pixelflow-dev-worker-execution",
        }
    assert ("ecs:UpdateService" in actions) == (operation in ("deploy", "rehearse"))
    if "ecs:UpdateService" in actions:
        (update,) = [rule for rule in policy["Statement"] if "ecs:UpdateService" in rule["Action"]]
        assert [x.split(":")[-1] for x in update["Condition"]["ArnEquals"]["ecs:task-definition"]] == [
            "2",
            "4",
        ]


@pytest.mark.parametrize("candidate", ["*", "2", "service:1", ""])
def test_no_arbitrary_session_target(candidate):
    with pytest.raises(ValueError):
        session_policy("deploy", "123456789012", "2", candidate)


def test_wrong_pixel_limit_or_duplicate_env_fails_closed():
    cases: list[list[dict[str, str]]] = [[{"name": "MAX_IMAGE_BYTES", "value": "10485760"}], []]
    for env in cases:
        source = deepcopy(DOC)
        entries: list[dict[str, str]] = source["taskDefinition"]["containerDefinitions"][0]["environment"]
        if env:
            entries.extend(env)
        else:
            entries[1]["value"] = "17000000"
        with pytest.raises(RuntimeError, match="pixel limit"):
            r.revision(source, IMAGE)


def test_registered_drift_rejected():
    request = r.revision(DOC, IMAGE)
    for name, change in [("stopTimeout", 10), ("image", "repo@wrong"), ("portMappings", [{}])]:
        candidate = deepcopy(NEW)
        candidate["containerDefinitions"][0][name] = change
        with pytest.raises(
            RuntimeError, match="Unexpected task configuration" if name == "stopTimeout" else "differs"
        ):
            r.same_registration(request, {"taskDefinition": candidate, "tags": DOC["tags"]})
    with pytest.raises(RuntimeError, match="lost"):
        r.same_registration(request, DOC)


def test_simulation_rolls_back_to_proven_25_mib(ecs):
    previous = dict(NEW, revision=4, taskDefinitionArn="worker:4")
    ecs.describe_services.side_effect = [state(previous), state(NEW), state(NEW), state(previous, updated=2)]
    ecs.describe_tasks.side_effect = [running(NEW), running(previous)]
    with pytest.raises(RuntimeError, match="Controlled verifier"):
        r.roll(ecs, previous, NEW, rehearse=True)
    assert ecs.update_service.call_args_list == [change(NEW), change(previous)]


def test_failed_restoration_stays_red(ecs, capsys, monkeypatch):
    ticks = iter([0, 1, 2, 603])
    monkeypatch.setattr(r.time, "monotonic", lambda: next(ticks))
    ecs.describe_services.side_effect = [state(OLD), state(NEW), state(NEW), state(NEW)]
    with pytest.raises(RuntimeError, match="not observed"):
        r.roll(ecs, OLD, NEW, rehearse=True)
    assert "ROLLBACK UNVERIFIED" in capsys.readouterr().out


def test_task_specific_runtime_evidence():
    logs = Mock()
    event = {"event": "worker_started", "maxImageBytes": 26214400, "maxImagePixels": 16000000}
    logs.get_log_events.return_value = {"events": [{"message": json.dumps(event)}]}
    tasks = [{"taskArn": "cluster/task1"}]
    r.verify_runtime(logs, tasks)
    assert logs.get_log_events.call_args.kwargs["logStreamName"] == "ecs/worker/task1"
    event["maxImageBytes"] = 10485760
    logs.get_log_events.return_value = {"events": [{"message": json.dumps(event)}]}
    with pytest.raises(RuntimeError, match="Runtime"):
        r.verify_runtime(logs, tasks)


def test_publish_does_not_invoke_ecs_and_invalid_manifest_stops(monkeypatch):
    client = Mock()
    publish = Mock()
    monkeypatch.setattr(r, "publish", publish)
    r.execute("publish", client, "123456789012", SHA, {"SCANNED_DIGEST": CONFIG})
    client.assert_called_once_with("ecr")
    publish.assert_called_once()
    with pytest.raises(RuntimeError, match="manifest"):
        r.execute(
            "register",
            client,
            "123456789012",
            SHA,
            {"APPROVED_CONFIG": CONFIG, "APPROVED_MANIFEST": "latest"},
        )
    client.return_value.register_task_definition.assert_not_called()


@pytest.fixture
def revisions(ecs, monkeypatch):
    account = "123456789012"
    prefix = f"arn:aws:ecs:{r.REGION}:{account}:task-definition/{r.SERVICE}:"
    repo = f"{account}.dkr.ecr.{r.REGION}.amazonaws.com/{r.SERVICE}"
    iam = f"arn:aws:iam::{account}:role/{r.SERVICE}"
    old: dict[str, Any] = deepcopy(OLD)
    old.update(taskDefinitionArn=prefix + "2", taskRoleArn=iam + "-task", executionRoleArn=iam + "-execution")
    old["containerDefinitions"][0]["image"] = repo + "@sha256:" + "1" * 64
    doc = {"taskDefinition": old, "tags": DOC["tags"]}
    candidate = dict(
        r.revision(doc, repo + "@" + DIGEST), revision=3, status="ACTIVE", taskDefinitionArn=prefix + "3"
    )
    ecs.describe_task_definition.side_effect = [doc, {"taskDefinition": candidate, "tags": DOC["tags"]}]
    ecs.register_task_definition.return_value = {"taskDefinition": candidate}
    monkeypatch.setattr(r, "manifest", lambda *args: DIGEST)
    return account, old, candidate


@pytest.mark.parametrize("available", [True, False])
def test_deployment_requires_rollback_manifest(ecs, revisions, monkeypatch, available):
    account, old, candidate = revisions
    ecs.describe_services.return_value = state(old)
    ecs.describe_tasks.return_value = running(old)
    rollback = old["containerDefinitions"][0]["image"].split("@")[1]
    ecr = Mock()
    ecr.batch_get_image.return_value = (
        {"images": [{"imageId": {"imageDigest": rollback}}]}
        if available
        else {"images": [], "failures": [{"failureCode": "ImageNotFound"}]}
    )
    roll = Mock()
    monkeypatch.setattr(r, "roll", roll)
    args = {"APPROVED_CONFIG": CONFIG, "APPROVED_MANIFEST": DIGEST, "PREVIOUS": "2", "CANDIDATE": "3"}
    clients = {"ecr": ecr, "ecs": ecs, "logs": Mock()}
    if available:
        r.execute("deploy", clients.get, account, SHA, args)
        roll.assert_called_once_with(ecs, old, candidate, logs=clients["logs"], rehearse=False)
    else:
        with pytest.raises(RuntimeError, match="Rollback image"):
            r.execute("deploy", clients.get, account, SHA, args)
        roll.assert_not_called()
    ecr.batch_get_image.assert_called_once_with(
        repositoryName=r.SERVICE, imageIds=[{"imageDigest": rollback}]
    )


def test_register_only_with_zero_tasks(ecs, revisions):
    account, old, _ = revisions
    response = state(old)
    response["services"][0].update(desiredCount=0, runningCount=0)
    ecs.describe_services.return_value = response
    r.execute(
        "register",
        lambda _: ecs,
        account,
        SHA,
        {"APPROVED_CONFIG": CONFIG, "APPROVED_MANIFEST": DIGEST, "PREVIOUS": "2"},
    )
    ecs.register_task_definition.assert_called_once()
    ecs.update_service.assert_not_called()
