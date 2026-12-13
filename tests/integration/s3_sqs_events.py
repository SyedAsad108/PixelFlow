"""Bounded live checks against a newly deployed, otherwise idle PixelFlow stack."""

import argparse
import json
import os
import subprocess
import time
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote_plus
from uuid import uuid4

from PIL import Image

TF_DIR = Path(__file__).resolve().parents[2] / "terraform"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def event_keys(body, bucket, allowed):
    """Accept only messages fully owned by this run, including all records."""
    payload = json.loads(body)
    if payload.get("Event") == "s3:TestEvent" and payload.get("Bucket") == bucket:
        return set()
    keys = set()
    for record in payload.get("Records", []):
        s3 = record["s3"]
        key = unquote_plus(s3["object"]["key"])
        require(
            record["eventSource"] == "aws:s3"
            and record["eventName"].startswith("ObjectCreated:")
            and s3["bucket"]["name"] == bucket
            and key in allowed,
            "Unrelated event encountered. Stopping without deleting it.",
        )
        keys.add(key)
    require(keys, "Unrecognized message. Stopping without deleting it.")
    return keys


class LiveChecks:
    def __init__(self, session, cfg, account):
        self.s3 = session.client("s3")
        self.sqs = session.client("sqs")
        self.account = account
        self.source, self.output = cfg["input_bucket"], cfg["output_bucket"]
        self.jobs, self.dlq = cfg["queue_url"], cfg["dlq_url"]
        self.prefix = f"uploads/phase2-{uuid4().hex}"
        self.objects = []
        self.receipts = {}
        self.owned = set()
        stream = BytesIO()
        Image.new("RGB", (48, 32), "teal").save(stream, "JPEG")
        self.jpeg = stream.getvalue()

    def preflight(self, region, environment):
        prefix = f"pixelflow-{environment}"
        for bucket, role in [(self.source, "originals"), (self.output, "thumbnails")]:
            require(bucket.startswith(f"{prefix}-{role}-"), "Unexpected bucket name")
            args = {"Bucket": bucket, "ExpectedBucketOwner": self.account}
            block = self.s3.get_public_access_block(**args)["PublicAccessBlockConfiguration"]
            require(len(block) == 4 and all(block.values()), "Public access block incomplete")
            require(
                not self.s3.get_bucket_policy_status(**args)["PolicyStatus"]["IsPublic"],
                "Bucket policy is public",
            )
            conf = self.s3.get_bucket_notification_configuration(**args)
            if bucket == self.output:
                require(
                    not any(k.endswith("Configuration") or k.endswith("Configurations") for k in conf),
                    "Output has event notifications",
                )
            else:
                routes = conf.get("QueueConfigurations", [])
                require(
                    len(routes) == 1 and routes[0]["Events"] == ["s3:ObjectCreated:*"],
                    "Missing upload event rule",
                )
                destination = routes[0]["QueueArn"]

        for url, name in [(self.jobs, "jobs"), (self.dlq, "dlq")]:
            attrs = self.sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["All"])["Attributes"]
            arn = f"arn:aws:sqs:{region}:{self.account}:{prefix}-{name}"
            require(
                attrs["QueueArn"] == arn and attrs.get("SqsManagedSseEnabled") == "true",
                "Unexpected queue identity or missing encryption",
            )
            require(
                int(attrs["ApproximateNumberOfMessagesNotVisible"]) == 0
                and int(attrs["ApproximateNumberOfMessagesDelayed"]) == 0
                and int(attrs["ApproximateNumberOfMessages"]) <= (1 if name == "jobs" else 0),
                "Run only on idle Phase 2 queues",
            )
            if name == "jobs":
                require(destination == arn, "Input events target the wrong queue")
                self.visibility = int(attrs["VisibilityTimeout"])
                retry = json.loads(attrs["RedrivePolicy"])
                self.limit = int(retry["maxReceiveCount"])
                require(
                    5 <= self.visibility <= 180 and 2 <= self.limit <= 5,
                    "This bounded test expects 5–180s visibility and 2–5 receives",
                )
            else:
                require(retry["deadLetterTargetArn"] == arn, "Wrong redrive target")
        print("PASS private buckets, upload route, output isolation and encrypted queues")

    def upload(self, name, output=False):
        bucket = self.output if output else self.source
        key = f"{self.prefix}/{name}.jpg"
        self.s3.put_object(
            Bucket=bucket,
            Key=key,
            Body=self.jpeg,
            ContentType="image/jpeg",
            ExpectedBucketOwner=self.account,
            IfNoneMatch="*",
        )
        self.objects.append((bucket, key))
        self.owned.add(key)
        return key

    def acknowledge(self, url, message):
        token = (url, message["MessageId"])
        self.sqs.delete_message(QueueUrl=url, ReceiptHandle=self.receipts[token])
        del self.receipts[token]

    def receive(self, url, wait=5):
        messages = self.sqs.receive_message(
            QueueUrl=url,
            WaitTimeSeconds=wait,
            MaxNumberOfMessages=1,
            MessageSystemAttributeNames=["ApproximateReceiveCount"],
        ).get("Messages", [])
        if not messages:
            return None
        message = messages[0]
        keys = event_keys(message["Body"], self.source, self.owned)
        self.receipts[url, message["MessageId"]] = message["ReceiptHandle"]
        if not keys:  # S3's destination validation probe.
            self.acknowledge(url, message)
            print("Handled input bucket s3:TestEvent")
            return None
        return message, keys

    def collect(self, expected):
        pending = expected.copy()
        deadline = time.monotonic() + 90
        while pending and time.monotonic() < deadline:
            item = self.receive(self.jobs)
            if item:
                message, keys = item
                require(keys <= expected, "Unexpected object key for this stage")
                print("ObjectCreated", self.source, sorted(keys))
                pending -= keys
                self.acknowledge(self.jobs, message)
        require(not pending, f"Missing {len(pending)} events")
        print(f"PASS {len(expected)} unique object keys delivered")

    def next_message(self, url, key, seconds=60):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            item = self.receive(url)
            if item:
                message, keys = item
                require(keys == {key}, "Wrong key during isolation check")
                return message
        raise RuntimeError("Expected isolated event did not arrive")

    def visibility_test(self):
        key = self.upload("visibility")
        first = self.next_message(self.jobs, key)
        start = time.monotonic()
        require(self.receive(self.jobs, wait=2) is None, "Event visible too early")
        second = self.next_message(self.jobs, key, self.visibility + 35)
        elapsed = time.monotonic() - start
        require(
            first["MessageId"] == second["MessageId"]
            and int(second["Attributes"]["ApproximateReceiveCount"]) >= 2
            and elapsed >= self.visibility - 2,
            "Unexpected visibility timeout behavior",
        )
        self.acknowledge(self.jobs, second)
        print(f"PASS same message returned after {elapsed:.1f}s")

    def redrive_test(self):
        key = self.upload("redrive")
        # Accelerate only this disposable message. Never alter the queue default.
        for attempt in range(1, self.limit + 1):
            message = self.next_message(self.jobs, key)
            require(
                int(message["Attributes"]["ApproximateReceiveCount"]) == attempt, "Unexpected receive count"
            )
            print(f"Unacknowledged receive {attempt}/{self.limit}")
            self.sqs.change_message_visibility(
                QueueUrl=self.jobs, ReceiptHandle=message["ReceiptHandle"], VisibilityTimeout=2
            )
        # A further receive on the source prompts SQS to move the exhausted message.
        deadline = time.monotonic() + 75
        while time.monotonic() < deadline:
            require(self.receive(self.jobs, wait=3) is None, "Retry limit exceeded")
            item = self.receive(self.dlq, wait=3)
            if item:
                failed, keys = item
                require(keys == {key}, "Wrong message in DLQ")
                self.receipts.pop((self.jobs, message["MessageId"]), None)
                self.acknowledge(self.dlq, failed)
                print("PASS dedicated event reached DLQ and was removed")
                return
        raise RuntimeError("No DLQ delivery within 75 seconds")

    def cleanup(self):
        failures = []
        for (url, _), handle in self.receipts.items():
            try:
                self.sqs.delete_message(QueueUrl=url, ReceiptHandle=handle)
            except Exception as exc:
                failures.append(type(exc).__name__)
        for bucket, key in self.objects:
            try:
                self.s3.delete_object(Bucket=bucket, Key=key, ExpectedBucketOwner=self.account)
            except Exception as exc:
                failures.append(type(exc).__name__)
        require(not failures, f"Inspect {self.prefix} for incomplete cleanup: {failures}")
        print(f"Removed {len(self.objects)} test objects")

    def run(self):
        print("Test prefix", self.prefix)
        try:
            require(self.receive(self.jobs, wait=2) is None, "Source queue busy")
            self.collect({self.upload("single + space")})
            self.collect({self.upload(f"batch-{i}") for i in range(10)})
            self.upload("output-only", output=True)
            require(self.receive(self.jobs, wait=20) is None, "Unexpected output event")
            print("PASS no output event during 20-second poll")
            self.visibility_test()
            self.redrive_test()
            for url in (self.jobs, self.dlq):
                require(self.receive(url, wait=5) is None, "Residual test event detected")
        finally:
            self.cleanup()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run-live",
        action="store_true",
        required=True,
        help="Upload 14 fixtures to the isolated deployed stack",
    )
    parser.parse_args()
    import boto3

    account = os.environ["TF_VAR_expected_account_id"]
    region = os.environ["TF_VAR_aws_region"]
    environment = os.environ["TF_VAR_environment"]
    outputs = subprocess.check_output(["terraform", "output", "-json"], cwd=TF_DIR)
    cfg = {name: entry["value"] for name, entry in json.loads(outputs).items()}
    session = boto3.Session(region_name=region)
    require(
        session.client("sts").get_caller_identity()["Account"] == account and cfg["region"] == region,
        "Account or region mismatch",
    )
    checks = LiveChecks(session, cfg, account)
    checks.preflight(region, environment)
    checks.run()


if __name__ == "__main__":
    main()
