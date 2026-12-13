"""Live Phase 3 acceptance checks. Use only on the idle development stack."""

import argparse
import json
import logging
import multiprocessing as mp
import os
import subprocess
import sys
import time
from contextlib import closing
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import uuid4

from PIL import Image

from worker.image_processor import process_image
from worker.queue_service import parse_uploads, receive
from worker.storage_service import thumbnail_key
from worker.worker import LOGGER, Worker

ROOT = Path(__file__).resolve().parents[2]


def check(ok, description):
    if not ok:
        raise RuntimeError(description)


def fixture(index):
    shape = [(640, 480), (320, 640), (500, 500)][index % 3]
    fmt = ["JPEG", "PNG", "WEBP"][index % 3]
    stream = BytesIO()
    Image.new("RGB", shape, (index * 4 % 255, 60, 160)).save(stream, fmt)
    return stream.getvalue(), fmt.lower()


def crash_target(prefix, pipe):
    """Pause only the test child at the S3 write boundary, never production code."""
    worker = Worker.from_env(prefix)
    message = receive(worker.sqs, worker.url)
    check(message is not None, "Crash fixture not delivered")
    assert message is not None
    uploads = parse_uploads(message["Body"], worker.storage.source, prefix)

    def before_write(key, data):
        pipe.send((message["MessageId"], uploads[0].key, len(data)))
        pipe.recv()  # The parent terminates this process while the receipt is outstanding.

    storage_obj: Any = worker.storage
    storage_obj.upload = before_write
    worker.handle(message)


class Verification:
    def __init__(self):
        self.prefix = f"uploads/phase3-{uuid4().hex}/"
        self.worker = Worker.from_env(self.prefix)
        self.s3, self.sqs = self.worker.storage.s3, self.worker.sqs
        self.url = self.worker.url
        self.source = self.worker.storage.source
        self.target = self.worker.storage.target
        self.account = self.worker.storage.account
        self.keys = set()
        self.outputs = set()
        self.dlq = self.url.removesuffix("-jobs") + "-dlq"

    def attributes(self, url):
        return self.sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["All"])["Attributes"]

    def preflight(self, *, allow_retained_dlq=False):
        check(self.account == os.environ["TF_VAR_expected_account_id"], "Unexpected account")
        check(os.environ["AWS_REGION"] == os.environ["TF_VAR_aws_region"], "Unexpected region")
        check(
            self.source.startswith("pixelflow-dev-originals-")
            and self.target.startswith("pixelflow-dev-thumbnails-")
            and self.url.endswith("/pixelflow-dev-jobs"),
            "Use the dev stack only",
        )
        for bucket in (self.source, self.target):
            listing = self.s3.list_objects_v2(Bucket=bucket, ExpectedBucketOwner=self.account, MaxKeys=1)
            check(listing["KeyCount"] == 0, "Use empty Phase 3 test buckets")
        main = self.attributes(self.url)
        failed = self.attributes(self.dlq)
        for attrs in [main] if allow_retained_dlq else [main, failed]:
            check(
                all(
                    int(attrs["ApproximateNumberOfMessages" + suffix]) == 0
                    for suffix in ("", "NotVisible", "Delayed")
                ),
                "Use idle queues",
            )
        policy = json.loads(main["RedrivePolicy"])
        self.visibility = int(main["VisibilityTimeout"])
        check(
            self.visibility == 120
            and int(policy["maxReceiveCount"]) == 3
            and policy["deadLetterTargetArn"] == failed["QueueArn"],
            "Unexpected retry policy",
        )
        print(datetime.now(UTC).isoformat(), "Verified idle development stack", self.prefix)

    def put(self, name, data):
        key = self.prefix + name
        self.s3.put_object(
            Bucket=self.source, Key=key, Body=data, ExpectedBucketOwner=self.account, IfNoneMatch="*"
        )
        self.keys.add(key)
        return key

    def verify(self, key, data):
        output = thumbnail_key(key)
        response = self.s3.get_object(Bucket=self.target, Key=output, ExpectedBucketOwner=self.account)
        with closing(response["Body"]) as stream:
            thumbnail = stream.read()
        check(response["ContentType"] == "image/jpeg", "Incorrect S3 Content-Type")
        check(thumbnail == process_image(data).thumbnail, "Thumbnail data mismatch")
        with Image.open(BytesIO(thumbnail)) as image:
            image.load()
            check(
                image.format == "JPEG" and image.mode == "RGB" and max(image.size) == 300,
                "Expected a decodable 300px RGB JPEG",
            )
        self.outputs.add(output)

    def start(self, mode):
        return subprocess.Popen(
            [sys.executable, "-m", "worker.worker", mode, "--prefix", self.prefix],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            text=True,
        )

    def finish(self, proc, expected):
        try:
            stdout, _ = proc.communicate(timeout=150)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise
        entries = [json.loads(line) for line in stdout.splitlines()]
        for entry in entries:
            if entry["level"] == "ERROR":
                print(json.dumps(entry))
        check(proc.returncode == 0, "Worker process failed")
        writes = [e for e in entries if e["event"] == "thumbnail_written"]
        ack = {e["messageId"] for e in entries if e["event"] == "acknowledged"}
        check(
            {w["thumbnailKey"] for w in writes} == {thumbnail_key(k) for k in expected},
            "Incorrect set of outputs",
        )
        check({w["messageId"] for w in writes} == ack, "Missing SQS acknowledgement")
        if len(expected) == 1:
            print(json.dumps(writes[0]))
        for key, data in expected.items():
            self.verify(key, data)
        print(
            f"PASS worker {entries[0]['workerId']} exited, {len(ack)} messages acknowledged, "
            f"{len(expected)} JPEGs downloaded and verified"
        )

    def valid_cases(self):
        data, fmt = fixture(0)
        key = self.put(f"one + café.{fmt}", data)
        self.finish(self.start("--once"), {key: data})

        # Start the consumer first. The 50 uploads are sequential, not a load benchmark.
        batch = {}
        with self.start("--drain") as proc:
            try:
                for index in range(50):
                    data, fmt = fixture(index)
                    batch[self.put(f"batch-{index}.{fmt}", data)] = data
            except BaseException:
                proc.kill()
                raise
            self.finish(proc, batch)

        backlog = {}
        for index in range(3):
            data, fmt = fixture(index + 50)
            backlog[self.put(f"backlog-{index}.{fmt}", data)] = data
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            visible = int(self.attributes(self.url)["ApproximateNumberOfMessages"])
            if visible >= len(backlog):
                break
            time.sleep(3)
        check(visible >= len(backlog), "No visible backlog while worker stopped")
        print(f"PASS worker stopped, {visible} messages visible before restart")
        self.finish(self.start("--drain"), backlog)

    def crash_recovery(self):
        data, fmt = fixture(55)
        key = self.put(f"crash.{fmt}", data)
        ctx = mp.get_context("spawn")
        parent, child = ctx.Pipe()
        proc = ctx.Process(target=crash_target, args=(self.prefix, child))
        proc.start()
        child.close()
        try:
            check(parent.poll(45), "Crash worker did not reach upload boundary")
            message_id, received_key, length = parent.recv()
            start = time.monotonic()
            check(received_key == key and length > 0, "Wrong crash fixture")
        finally:
            proc.terminate()
            proc.join(10)
            parent.close()
        check(proc.exitcode not in (None, 0), "Worker did not terminate abruptly")
        print(f"Terminated child PID {proc.pid} before S3 PUT, message {message_id}")
        result = self.s3.list_objects_v2(
            Bucket=self.target, Prefix=thumbnail_key(key), ExpectedBucketOwner=self.account
        )
        check(result["KeyCount"] == 0, "Unexpected output before recovery")
        replacement = Worker.from_env(self.prefix)
        while time.monotonic() - start < self.visibility + 45:
            message = receive(replacement.sqs, replacement.url)
            if message:
                elapsed = time.monotonic() - start
                check(
                    message["MessageId"] == message_id
                    and int(message["Attributes"]["ApproximateReceiveCount"]) >= 2,
                    "Did not receive the original message again",
                )
                check(replacement.handle(message), "Replacement failed to acknowledge")
                self.verify(key, data)
                print(f"PASS same message recovered after {elapsed:.1f}s, JPEG verified")
                return
        raise RuntimeError("Timed out waiting for crash redelivery")

    def corrupt_cases(self):
        # Override only the test receives so the two corrupt cases finish promptly.
        bad = {self.put("text.jpg", b"plain text"), self.put("truncated.jpg", fixture(0)[0][:-50])}
        attempts: dict[str, list[int]] = {key: [] for key in bad}
        isolated: set[str] = set()
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline and isolated != bad:
            response = self.sqs.receive_message(
                QueueUrl=self.url,
                WaitTimeSeconds=2,
                MaxNumberOfMessages=1,
                VisibilityTimeout=5,
                MessageSystemAttributeNames=["ApproximateReceiveCount"],
            )
            for message in response.get("Messages", []):
                uploads = parse_uploads(message["Body"], self.source, self.prefix)
                check(len(uploads) == 1 and uploads[0].key in bad, "Unexpected retry event")
                attempts[uploads[0].key].append(int(message["Attributes"]["ApproximateReceiveCount"]))
                check(not self.worker.handle(message), "Invalid image acknowledged")
            failed = receive(self.sqs, self.dlq, wait_seconds=1)
            if failed:
                uploads = parse_uploads(failed["Body"], self.source, self.prefix)
                check(len(uploads) == 1 and uploads[0].key in bad, "Unrelated DLQ message")
                key = uploads[0].key
                check(attempts[key] == [1, 2, 3], "Unexpected retry sequence")
                # Only the verifier removes its own inspected disposable DLQ fixtures.
                self.sqs.delete_message(QueueUrl=self.dlq, ReceiptHandle=failed["ReceiptHandle"])
                isolated.add(key)
        check(isolated == bad, "Corrupt messages did not reach the DLQ")
        print("PASS both corrupt images failed on attempts 1, 2, 3 and reached DLQ")

    def cleanup(self):
        errors = []
        for bucket, keys in [(self.source, self.keys), (self.target, {thumbnail_key(k) for k in self.keys})]:
            try:
                listed = self.s3.list_objects_v2(Bucket=bucket, ExpectedBucketOwner=self.account)
                existing = {obj["Key"] for obj in listed.get("Contents", [])}
                owned = existing & keys
                if owned:
                    removed = self.s3.delete_objects(
                        Bucket=bucket,
                        ExpectedBucketOwner=self.account,
                        Delete={"Objects": [{"Key": k} for k in sorted(owned)]},
                    )
                    check(not removed.get("Errors"), "Fixture deletion failed")
                print("Removed", len(owned), "objects from", bucket)
                if bucket == self.target:
                    check(owned == self.outputs, "Unexpected thumbnail set")
            except Exception as exc:
                errors.append(type(exc).__name__)
        check(not errors, f"Inspect run {self.prefix} after cleanup errors {errors}")

    def run(self):
        self.preflight()
        try:
            self.valid_cases()
            self.crash_recovery()
            self.corrupt_cases()
            for url in (self.url, self.dlq):
                check(receive(self.sqs, url, wait_seconds=3) is None, "Unexpected residual event")
            print("PASS 55 valid images, 2 corrupt images, both queues quiet")
        finally:
            self.cleanup()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run-live",
        required=True,
        action="store_true",
        help="Run 57 small uploads against the idle Phase 3 dev stack",
    )
    parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s", stream=sys.stdout)
    LOGGER.setLevel(logging.INFO)
    Verification().run()
