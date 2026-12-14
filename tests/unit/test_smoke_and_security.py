"""Unit tests for scripts/smoke_test.py, functional rollback B, and scripts/security_scan.py."""

from __future__ import annotations

import hashlib
import io
import json
from copy import deepcopy
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
import yaml  # type: ignore[import-untyped]
from PIL import Image

from scripts import check_image, release_worker, security_scan, smoke_test


def test_smoke_image_strips_metadata_and_validates():
    png = smoke_test.build_smoke_image(width=320, height=240, fmt="PNG")
    assert len(png) > 0
    # Valid JPEG thumbnail stripped of EXIF passes validation
    buf = io.BytesIO()
    Image.new("RGB", (300, 225), (10, 20, 30)).save(buf, format="JPEG", quality=85)
    meta = smoke_test.validate_output_image(buf.getvalue())
    assert meta["format"] == "JPEG"
    assert (meta["width"], meta["height"]) == (300, 225)
    assert meta["sha256"] == hashlib.sha256(buf.getvalue()).hexdigest()


def test_smoke_validation_rejects_retained_exif_and_wrong_format():
    raw_jpg = smoke_test.build_smoke_image(width=200, height=150, fmt="JPEG")
    with pytest.raises(RuntimeError, match="EXIF"):
        smoke_test.validate_output_image(raw_jpg)

    buf = io.BytesIO()
    Image.new("RGB", (200, 150)).save(buf, format="PNG")
    with pytest.raises(RuntimeError, match="Unexpected thumbnail format"):
        smoke_test.validate_output_image(buf.getvalue(), expected_formats={"JPEG"})


def test_temporary_worker_capacity_wakes_zero_and_restores():
    ecs = Mock()
    ecs.describe_services.side_effect = [
        {"services": [{"desiredCount": 0, "runningCount": 0}]},
        {"services": [{"desiredCount": 1, "runningCount": 1}]},
    ]
    with smoke_test.temporary_worker_capacity(
        ecs, "pixelflow-dev", "pixelflow-dev-worker", scale_if_zero=True
    ) as info:
        assert info == {"adjusted": True, "originalDesired": 0}
    assert ecs.update_service.call_args_list[0].kwargs["desiredCount"] == 1
    assert ecs.update_service.call_args_list[1].kwargs["desiredCount"] == 0


def test_direct_smoke_succeeds_and_always_cleans_up():
    thumb = io.BytesIO()
    Image.new("RGB", (300, 225)).save(thumb, format="JPEG", quality=85)
    thumb_bytes = thumb.getvalue()

    s3 = Mock()
    s3.head_object.return_value = {}
    s3.get_object.return_value = {"Body": io.BytesIO(thumb_bytes)}
    ddb = Mock()
    ddb.get_item.return_value = {
        "Item": {"status": {"S": "COMPLETED"}, "thumbnailKey": {"S": "thumbnails/t.jpg"}}
    }

    report: dict[str, Any] = smoke_test.run_direct_smoke(s3, ddb, "tbl", "in-b", "out-b", timeout_seconds=5)
    assert report["status"] == "PASSED"
    assert report["cleanup"] == {"inputDeleted": True, "outputDeleted": True}
    assert s3.delete_object.call_count == 2


def test_direct_smoke_cleans_up_even_on_failure():
    s3 = Mock()
    ddb = Mock()
    ddb.get_item.return_value = {"Item": {"status": {"S": "FAILED"}, "errorCode": {"S": "INVALID_IMAGE"}}}
    with pytest.raises(RuntimeError, match="INVALID_IMAGE"):
        smoke_test.run_direct_smoke(s3, ddb, "tbl", "in-b", "out-b", timeout_seconds=5)
    assert s3.delete_object.call_count == 2


def test_rollback_b_functional_smoke_failure_triggers_rollback_and_report(tmp_path):
    old: dict[str, Any] = {
        "taskDefinitionArn": "arn:aws:ecs:ap-south-1:123456789012:task-definition/pixelflow-dev-worker:2",
        "revision": 2,
        "containerDefinitions": [{"name": "worker", "image": "repo@sha256:" + "a" * 64}],
    }
    new: dict[str, Any] = deepcopy(old)
    new.update(
        taskDefinitionArn="arn:aws:ecs:ap-south-1:123456789012:task-definition/pixelflow-dev-worker:3",
        revision=3,
    )
    new["containerDefinitions"][0]["image"] = "repo@sha256:" + "b" * 64

    def state(td, dep="dep-1", updated=1):
        return {
            "failures": [],
            "services": [
                {
                    "status": "ACTIVE",
                    "desiredCount": 1,
                    "runningCount": 1,
                    "pendingCount": 0,
                    "taskDefinition": td["taskDefinitionArn"],
                    "deploymentController": {"type": "ECS"},
                    "deploymentConfiguration": {
                        "strategy": "ROLLING",
                        "minimumHealthyPercent": 100,
                        "maximumPercent": 200,
                        "deploymentCircuitBreaker": {"enable": True, "rollback": True},
                    },
                    "deployments": [
                        {
                            "id": dep,
                            "status": "PRIMARY",
                            "taskDefinition": td["taskDefinitionArn"],
                            "rolloutState": "COMPLETED",
                            "updatedAt": updated,
                        }
                    ],
                }
            ],
        }

    def tasks(td):
        return {
            "failures": [],
            "tasks": [
                {
                    "taskDefinitionArn": td["taskDefinitionArn"],
                    "lastStatus": "RUNNING",
                    "healthStatus": "HEALTHY",
                    "containers": [
                        {
                            "name": "worker",
                            "lastStatus": "RUNNING",
                            "healthStatus": "HEALTHY",
                            "imageDigest": td["containerDefinitions"][0]["image"].split("@")[1],
                        }
                    ],
                }
            ],
        }

    ecs = Mock()
    ecs.describe_services.side_effect = [
        state(old),
        state(new, "dep-new", 2),
        state(new, "dep-new", 2),
        state(old, "dep-old2", 3),
    ]
    ecs.update_service.side_effect = [
        {"service": state(new, "dep-new", 2)["services"][0]},
        {"service": state(old, "dep-old2", 3)["services"][0]},
    ]
    ecs.list_tasks.return_value = {"taskArns": ["t1"]}
    ecs.describe_tasks.side_effect = [tasks(new), tasks(old)]

    smoke_calls = []
    report_file = tmp_path / "release-report.json"

    def smoke_fn():
        smoke_calls.append("called")
        return {"status": "PASSED"}

    with pytest.raises(RuntimeError, match="functional smoke failure"):
        release_worker.roll(
            ecs,
            old,
            new,
            rehearse_functional=True,
            smoke_fn=smoke_fn,
            report_path=str(report_file),
        )
    # Smoke ran on candidate AND again on restored previous revision
    assert len(smoke_calls) == 2
    report = json.loads(report_file.read_text(encoding="utf-8"))
    assert report["rollback_status"] == "restored_and_verified"
    assert report["previous_revision"] == "2"
    assert report["new_revision"] == "3"


def test_security_scan_passes_repository_and_detects_leak(tmp_path):
    assert security_scan.scan_repository(Path(__file__).resolve().parents[2]) == []
    tf = tmp_path / "terraform"
    tf.mkdir()
    dummy = "AKIA" + "IOSFODNN7EXAMPLE"
    (tf / "bad.tf").write_text(f"# leak {dummy}\n", encoding="utf-8")
    hits = security_scan.scan_repository(tmp_path)
    assert any("AWS_ACCESS_KEY_ID" in h for h in hits)


def test_release_pipeline_yaml_valid():
    wf = yaml.load(
        Path(".github/workflows/release-pipeline.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader
    )
    assert "ci" in wf["jobs"] and "dev_deploy" in wf["jobs"] and "prod_promote" in wf["jobs"]
    assert wf["jobs"]["prod_promote"]["environment"] == "production"
    assert any(
        "needs.dev_deploy.outputs.image_uri" in s.get("env", {}).get("PROMOTED_IMAGE", "")
        for s in wf["jobs"]["prod_promote"]["steps"]
    )


def test_check_image_has_sbom_hook():
    import inspect

    sig = inspect.signature(check_image.check)
    assert "sbom" in sig.parameters
