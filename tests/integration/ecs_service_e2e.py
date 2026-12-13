"""Bounded ECS demonstration against the PixelFlow dev service. No local consumer."""

import argparse
import json
import os
import subprocess
import time
from contextlib import closing
from datetime import UTC, datetime
from io import BytesIO
from uuid import uuid4

import boto3
from PIL import Image

from tests.integration.sqs_worker_flow import ROOT, Verification, check, fixture
from worker.storage_service import image_id, thumbnail_key


def wait_for(description, probe, timeout, interval=4):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = probe()
        if result:
            return result
        time.sleep(interval)
    raise TimeoutError(description)


class CloudChecks(Verification):
    def __init__(self):
        super().__init__()
        self.cfg = json.loads(
            subprocess.check_output(
                ["terraform", "-chdir=terraform", "output", "-json", "worker_service"], cwd=ROOT
            )
        )
        self.cluster = self.cfg["cluster"]
        self.service = self.cfg["service"]
        self.batch = "phase5-" + uuid4().hex
        self.prefix = f"uploads/{self.batch}/"
        self.ecs = boto3.client("ecs", region_name=os.environ["AWS_REGION"])
        self.logs = boto3.client("logs", region_name=os.environ["AWS_REGION"])

    def running_task(self, exclude=None):
        response = self.ecs.describe_services(cluster=self.cluster, services=[self.service])
        svc = response["services"][0]
        check(
            svc["desiredCount"] == 1 and svc["launchType"] == "FARGATE",
            "This check requires a single fixed-capacity Fargate service",
        )
        if svc["runningCount"] != 1:
            return None
        listed = self.ecs.list_tasks(cluster=self.cluster, serviceName=self.service)["taskArns"]
        candidates = [arn for arn in listed if arn != exclude]
        if len(candidates) != 1:
            return None
        task = self.ecs.describe_tasks(cluster=self.cluster, tasks=candidates)["tasks"][0]
        if task["lastStatus"] != "RUNNING":
            return None
        check(
            task["group"] == f"service:{self.service}"
            and task["launchType"] == "FARGATE"
            and task["taskDefinitionArn"] == svc["taskDefinition"],
            "Unexpected service task",
        )
        check(task["containers"][0]["imageDigest"] == self.cfg["digest"], "Wrong deployed image")
        definition = self.ecs.describe_task_definition(taskDefinition=task["taskDefinitionArn"])[
            "taskDefinition"
        ]
        app = definition["containerDefinitions"][0]
        check(
            definition["taskRoleArn"].endswith("/" + self.cfg["task_role"])
            and definition["taskRoleArn"] != definition["executionRoleArn"],
            "Expected dedicated ECS roles",
        )
        check(
            not app.get("secrets")
            and not app.get("environmentFiles")
            and not {"AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"}.intersection(
                entry["name"] for entry in app["environment"]
            ),
            "Task definition must not supply credentials",
        )
        print(
            "RUNNING",
            task["taskArn"].split("/")[-1],
            task["containers"][0]["imageDigest"],
            "CPU",
            task["cpu"],
            "memory",
            task["memory"],
            "started",
            task.get("startedAt"),
        )
        return task["taskArn"]

    def events(self, arn):
        stream = "ecs/worker/" + arn.split("/")[-1]
        try:
            response = self.logs.get_log_events(
                logGroupName=self.cfg["log_group"], logStreamName=stream, startFromHead=True
            )
        except self.logs.exceptions.ResourceNotFoundException:
            return []
        events = []
        for event in response["events"]:
            try:
                events.append(json.loads(event["message"]))
            except json.JSONDecodeError:
                continue
        return events

    def verified_worker(self, arn):
        events = self.events(arn)
        for log in events:
            if (
                log.get("event") == "task_role_verified"
                and log.get("source") == "ecs-container"
                and log["role"] == self.cfg["task_role"]
                and any(
                    e.get("event") == "worker_started" and e["workerId"] == log["workerId"] for e in events
                )
            ):
                print("PASS CloudWatch startup", json.dumps(log))
                return log["workerId"]
        return None

    def check_acknowledged(self, arn, keys):
        events = self.events(arn)
        receipts = {e.get("messageId") for e in events if e.get("event") == "acknowledged"}
        finished = {
            e["imageId"]
            for e in events
            if e.get("event") == "thumbnail_written" and e["messageId"] in receipts
        }
        return {image_id(k) for k in keys} <= finished

    def upload_and_check(self, stem, count, arn, worker_id):
        keys = {}
        for n in range(count):
            data, fmt = fixture(n)
            key = self.put(f"{stem}-{n}.{fmt}", data)
            with Image.open(BytesIO(data)) as source:
                keys[key] = source.size

        def complete():
            rows = {r["originalKey"]: r for r in self.worker.jobs.batch(self.batch)}
            for key in keys:
                if key in rows:
                    check(rows[key]["status"] != "FAILED", "Unexpected failed fixture")
            if all(rows.get(key, {}).get("status") == "COMPLETED" for key in keys):
                return rows
            return None

        rows = wait_for("DynamoDB batch completion", complete, 300, interval=3)
        for key, (width, height) in keys.items():
            output = thumbnail_key(key)
            row = rows[key]
            check(
                row["workerId"] == worker_id and row["thumbnailKey"] == output and row["attempts"] == 1,
                "Unexpected worker, output key or retry",
            )
            obj = self.s3.get_object(Bucket=self.target, Key=output, ExpectedBucketOwner=self.account)
            with closing(obj["Body"]) as body:
                data = body.read()
            with Image.open(BytesIO(data)) as thumb:
                thumb.load()
                check(
                    thumb.format == "JPEG"
                    and thumb.mode == "RGB"
                    and obj["ContentType"] == "image/jpeg"
                    and len(data) == row["thumbnailSize"]
                    and max(thumb.size) == 300
                    and thumb.width * height == thumb.height * width
                    and thumb.size == (row["thumbnailWidth"], row["thumbnailHeight"]),
                    "Incorrect rendered JPEG or metadata",
                )
            self.outputs.add(output)
        wait_for("CloudWatch receipt acknowledgements", lambda: self.check_acknowledged(arn, keys), 90)
        print(
            "PASS",
            stem,
            count,
            "COMPLETED, downloaded JPEGs and acknowledgements verified",
            "worker",
            worker_id,
        )

    def run(self):
        check(self.cluster == "pixelflow-dev" and self.service == "pixelflow-dev-worker", "Wrong ECS service")
        self.preflight(allow_retained_dlq=True)
        first = wait_for("First running task", self.running_task, 240)
        worker = wait_for("Initial worker identity", lambda: self.verified_worker(first), 90)
        try:
            self.upload_and_check("first", 1, first, worker)
            self.upload_and_check("batch", 100, first, worker)
            # Stop only the exact task whose outputs we just verified, never the service.
            check(self.running_task() == first, "Task changed before the planned stop")
            self.ecs.stop_task(
                cluster=self.cluster,
                task=first,
                reason="PixelFlow Phase 5 supervised worker replacement check",
            )
            print("StopTask requested for", first.split("/")[-1], "desired count unchanged at one")
            second = wait_for("ECS replacement", lambda: self.running_task(first), 360)
            replacement = wait_for("Replacement identity", lambda: self.verified_worker(second), 100)
            check(replacement != worker, "Worker identity did not change")
            self.upload_and_check("replacement", 1, second, replacement)
            wait_for(
                "Graceful ECS shutdown log",
                lambda: any(
                    e.get("event") == "worker_stopped" and e["failedMessages"] == 0
                    for e in self.events(first)
                ),
                90,
            )
            print("PASS graceful ECS stop, automatic replacement, 102 outputs, batch", self.batch)
        finally:
            self.cleanup()
        print("Finished", datetime.now(UTC).isoformat())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run-live",
        required=True,
        action="store_true",
        help="Upload 102 small fixtures and stop one verified dev task",
    )
    parser.parse_args()
    CloudChecks().run()
