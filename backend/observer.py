"""Bounded, non-deleting DLQ inspection for API-owned jobs in a disposable demo."""

import os

import boto3

from worker.database import JobStore
from worker.queue_service import InvalidEvent, parse_uploads
from worker.storage_service import image_id


def observe(jobs, sqs, url):
    report = {"failed": 0, "skipped": 0}
    messages = sqs.receive_message(
        QueueUrl=url, MaxNumberOfMessages=10, WaitTimeSeconds=1, VisibilityTimeout=60
    ).get("Messages", [])
    for msg in messages:
        try:
            uploads = parse_uploads(msg["Body"], jobs.source, "uploads/")
        except InvalidEvent:
            report["skipped"] += 1
            continue
        for upload in uploads:
            row = jobs.get(image_id(upload.key))
            if (
                not row.get("ownerId")
                or row.get("originalKey") != upload.key
                or row.get("originalBucket") != jobs.source
                or row["status"] in {"COMPLETED", "FAILED"}
                or (upload.etag and row.get("originalETag", upload.etag) != upload.etag)
            ):
                report["skipped"] += 1
                continue
            status = jobs.reconcile_registered(row["imageId"], msg["MessageId"])
            report["failed" if status == "FAILED" else "skipped"] += 1
    return report


def handler(event, context):
    env = os.environ
    if env["ENVIRONMENT"] != "demo":
        raise RuntimeError("Observer restricted to isolated demo")
    jobs = JobStore(
        boto3.client("dynamodb"), env["DYNAMODB_TABLE"], env["INPUT_BUCKET"], env["OUTPUT_BUCKET"], 60
    )
    result = observe(jobs, boto3.client("sqs"), env["DLQ_URL"])
    print(result)
    return result
