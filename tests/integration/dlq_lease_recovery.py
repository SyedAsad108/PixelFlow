"""Phase 4 only. Run against an idle project stack and retain the failed DLQ fixture."""

import argparse
import json
import logging
import multiprocessing as mp
import os
import sys
import time
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from tests.integration.sqs_worker_flow import Verification, check, fixture
from worker.heartbeat import Heartbeat
from worker.queue_service import InvalidEvent, parse_uploads
from worker.reconcile import observe
from worker.storage_service import image_id, thumbnail_key
from worker.worker import LOGGER, Worker, WORKER_ID


def get_message(worker, visibility=15, timeout=40):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = worker.sqs.receive_message(
            QueueUrl=worker.url,
            WaitTimeSeconds=3,
            MaxNumberOfMessages=1,
            VisibilityTimeout=visibility,
            MessageSystemAttributeNames=["ApproximateReceiveCount"],
        )
        if response.get("Messages"):
            return response["Messages"][0]
    raise TimeoutError("No message arrived within the test window")


def key_of(worker, message):
    uploads = parse_uploads(message["Body"], worker.storage.source, worker.prefix)
    check(len(uploads) == 1, "Expected one fixture per receipt")
    return uploads[0].key


def paused_worker(prefix, pipe, after_put):
    worker = Worker.from_env(prefix)
    message = get_message(worker, visibility=12)
    original_put = worker.storage.upload

    def pause(key, data):
        if after_put:
            original_put(key, data)
        pipe.send((WORKER_ID, message["MessageId"], key_of(worker, message)))
        if not pipe.poll(45) or pipe.recv() != "continue":
            raise TimeoutError("Parent did not release the test child")
        if not after_put:
            original_put(key, data)

    storage_obj: Any = worker.storage
    storage_obj.upload = pause
    pipe.send(worker.handle(message))


class MetadataChecks(Verification):
    def __init__(self):
        super().__init__()
        self.batch = f"phase4-{uuid4().hex}"
        self.prefix = f"uploads/{self.batch}/"
        self.worker.prefix = self.prefix
        self.jobs = self.worker.jobs
        self.dlq = os.environ["DLQ_URL"]

    def item(self, key):
        return self.jobs.get(image_id(key))

    def head(self, key):
        info = self.s3.head_object(
            Bucket=self.target, Key=thumbnail_key(key), ExpectedBucketOwner=self.account
        )
        return info["ETag"], info["LastModified"]

    def valid(self):
        data, fmt = fixture(0)
        key = self.put(f"valid.{fmt}", data)
        event = get_message(self.worker)
        check(key_of(self.worker, event) == key, "Unexpected fixture")
        check(self.worker.handle(event), "Initial processing failed")
        self.verify(key, data)
        row, head = self.item(key), self.head(key)
        check(
            row["status"] == "COMPLETED"
            and row["attempts"] == 1
            and row["sqsReceiveCount"] == 1
            and row["workerId"] == WORKER_ID
            and row["originalSize"] == len(data)
            and row["originalFormat"] == "JPEG"
            and (row["originalWidth"], row["originalHeight"]) == (640, 480)
            and (row["thumbnailWidth"], row["thumbnailHeight"]) == (300, 225)
            and row["thumbnailSize"] > 0
            and row["processingTimeMs"] >= 0
            and row["thumbnailBucket"] == self.target
            and row["thumbnailKey"] == thumbnail_key(key)
            and row["batchId"] == self.batch
            and "claimToken" not in row
            and all(row.get(k) for k in ["uploadedAt", "createdAt", "processingStartedAt", "completedAt"]),
            "Wrong completion metadata",
        )
        print("PASS real JPEG metadata", json.dumps(row, default=str))
        # Replay the captured event through the same record handler. The original receipt
        # was already deleted. The race test below separately verifies actual SQS duplicates.
        parsed = parse_uploads(event["Body"], self.source, self.prefix)[0]
        guard = Heartbeat(self.jobs, self.sqs, self.url, event["ReceiptHandle"], 120)
        context = {"messageId": event["MessageId"], "attempt": 2}
        check(self.worker.process_record(parsed, context, guard), "Replay failed")
        check(self.item(key) == row and self.head(key) == head, "Replay modified completed job")
        print("PASS captured event replay, unchanged row and thumbnail")

    def interrupt(self, *, crash):
        data, fmt = fixture(1 if crash else 2)
        name = "crash" if crash else "race"
        key = self.put(f"{name}.{fmt}", data)
        ctx = mp.get_context("spawn")
        parent, child = ctx.Pipe()
        proc = ctx.Process(target=paused_worker, args=(self.prefix, child, crash))
        proc.start()
        child.close()
        try:
            check(parent.poll(40), "Child did not reach the S3 boundary")
            owner, msg_id, received_key = parent.recv()
            row = self.item(key)
            check(
                received_key == key
                and row["workerId"] == owner
                and owner != WORKER_ID
                and row["status"] == "PROCESSING"
                and row["attempts"] == 1,
                "Child did not own this fixture",
            )
            if crash:
                proc.terminate()
                proc.join(10)
                check(proc.exitcode not in (None, 0), "Crash did not terminate child")
                head = self.head(key)
                replay = get_message(self.worker, timeout=145)
                check(
                    replay["MessageId"] == msg_id and time.time() >= row["leaseUntil"],
                    "Expected the same message after lease expiry",
                )
                check(self.worker.handle(replay), "Could not reclaim expired lease")
                final = self.item(key)
                check(
                    final["status"] == "COMPLETED"
                    and final["attempts"] == 2
                    and final["sqsReceiveCount"] == 2
                    and final["workerId"] == WORKER_ID
                    and self.head(key) == head,
                    "Crash recovery replaced thumbnail or lost metadata",
                )
                print(
                    "PASS terminated after S3 PUT, expired lease reclaimed on attempt 2,"
                    " existing output checksum verified, original S3 timestamp unchanged"
                )
            else:
                # A second identical PUT creates another genuine S3 notification.
                self.s3.put_object(Bucket=self.source, Key=key, Body=data, ExpectedBucketOwner=self.account)
                duplicate = get_message(self.worker, visibility=18)
                check(
                    key_of(self.worker, duplicate) == key and duplicate["MessageId"] != msg_id,
                    "Expected a distinct SQS receipt for the same key",
                )
                check(not self.worker.handle(duplicate), "Busy job incorrectly acknowledged")
                time.sleep(13)  # Longer than the initial lease and the first receipt visibility.
                active = self.item(key)
                check(
                    active["leaseUntil"] > row["leaseUntil"]
                    and active["leaseUntil"] > time.time()
                    and active["attempts"] == 1
                    and active["workerId"] == owner,
                    "Lease renewal did not protect the active owner",
                )
                check(
                    not self.sqs.receive_message(QueueUrl=self.url, WaitTimeSeconds=1).get("Messages"),
                    "Active receipt was not extended",
                )
                parent.send("continue")
                check(parent.poll(15) and parent.recv(), "Owner failed to commit")
                proc.join(10)
                check(proc.exitcode == 0, "Child did not exit successfully")
                committed = self.item(key)
                again = get_message(self.worker)
                check(
                    again["MessageId"] == duplicate["MessageId"] and self.worker.handle(again),
                    "Duplicate was not acknowledged after completion",
                )
                check(
                    committed["status"] == "COMPLETED"
                    and committed["attempts"] == 1
                    and self.item(key) == committed,
                    "Duplicate changed the completed row",
                )
                print(
                    f"PASS owners {owner} and {WORKER_ID}, one claim, lease and visibility"
                    " renewed, duplicate acknowledged only after completion"
                )
        finally:
            if proc.is_alive():
                proc.terminate()
                proc.join(10)
            parent.close()
        self.verify(key, data)

    def observe_fixture(self):
        # A previous demonstration may have retained DLQ evidence. The prefix
        # check runs before any database write. Never acknowledge a DLQ message.
        for _ in range(20):
            try:
                return observe(self.worker, self.dlq, wait=2, hide=5)
            except InvalidEvent:
                print("Skipped an out-of-scope DLQ event without modifying its job")
        raise RuntimeError("Too many unrelated events for an isolated demonstration")

    def mixed(self):
        data, fmt = fixture(3)
        bad = self.put("corrupt.jpg", b"deliberately invalid JPEG")
        good = self.put(f"mixed.{fmt}", data)
        attempts = []
        complete = False
        for _ in range(4):
            message = get_message(self.worker, visibility=4)
            key = key_of(self.worker, message)
            check(key in (good, bad), "Unrelated event in mixed test")
            ok = self.worker.handle(message)
            row = self.item(key)
            if key == good:
                check(ok and row["status"] == "COMPLETED", "Valid sibling failed")
                self.verify(key, data)
                complete = True
            else:
                check(
                    not ok
                    and row["status"] == "RETRYING"
                    and row["errorCode"] == "INVALID_IMAGE"
                    and row["attempts"] == row["sqsReceiveCount"],
                    "Failed fixture did not record retry",
                )
                attempts.append(int(row["attempts"]))
        check(complete and attempts == [1, 2, 3], "Expected three attempts and one valid output")
        for _ in range(8):
            # A receive after visibility expiry lets SQS perform native redrive.
            check(
                not self.sqs.receive_message(QueueUrl=self.url, WaitTimeSeconds=3).get("Messages"),
                "Unexpected source event",
            )
            result = self.observe_fixture()
            if result:
                break
        check(result == {image_id(bad): "FAILED"}, "No matching DLQ reconciliation")
        failed = self.item(bad)
        check(
            failed["errorCode"] == "INVALID_IMAGE"
            and failed["attempts"] == 3
            and failed["dlqMessageId"]
            and "thumbnailKey" not in failed,
            "Missing terminal evidence",
        )
        time.sleep(6)
        check(
            self.observe_fixture() == result and self.item(bad) == failed,
            "DLQ message not retained or repeated reconciliation changed the terminal row",
        )
        print("PASS mixed uploads, RETRYING 1/2/3 then FAILED, DLQ event retained and observed twice")

    def run(self):
        self.preflight(allow_retained_dlq=True)
        check(
            self.jobs.table == "pixelflow-dev-jobs" and self.dlq.endswith("/pixelflow-dev-dlq"),
            "Unexpected metadata table or DLQ",
        )
        try:
            self.valid()
            self.interrupt(crash=False)
            self.interrupt(crash=True)
            self.mixed()
            for _ in range(15):
                rows = list(self.jobs.batch(self.batch))
                if len(rows) == 5 and all(r["status"] in ("FAILED", "COMPLETED") for r in rows):
                    break
                time.sleep(1)
            check(
                {r["imageId"] for r in rows} == {image_id(k) for k in self.keys}
                and len(rows) == 5
                and sum(r["status"] == "COMPLETED" for r in rows) == 4,
                "Incorrect GSI batch results",
            )
            print("PASS batchId-index", self.batch, "5 unique rows, 4 COMPLETED, 1 FAILED")
        finally:
            self.cleanup()
        print("Finished", datetime.now(UTC).isoformat())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-live", action="store_true", required=True)
    parser.parse_args()
    os.environ["LEASE_SECONDS"] = "6"
    logging.basicConfig(level=logging.WARNING, format="%(message)s", stream=sys.stdout)
    LOGGER.setLevel(logging.INFO)
    MetadataChecks().run()
