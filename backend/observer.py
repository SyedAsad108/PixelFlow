"""Bounded, non-deleting DLQ inspection, S3 archival, failure classification and optional SNS alerts."""

import json
import os
from datetime import UTC, datetime

import boto3
from botocore.exceptions import ClientError

from worker.database import JobStore
from worker.errors import classify_failure
from worker.queue_service import InvalidEvent, parse_uploads
from worker.storage_service import image_id


def _archive_message(s3, bucket, account_id, image, msg, upload, failure_type):
    if s3 is None or not bucket:
        return None
    key = f"dlq-archive/{image}/{msg['MessageId']}.json"
    payload = json.dumps(
        {
            "imageId": image,
            "messageId": msg["MessageId"],
            "observedAt": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "failureType": failure_type,
            "s3Bucket": upload.key,
            "etag": upload.etag,
            "body": msg.get("Body", ""),
        },
        separators=(",", ":"),
    ).encode()
    kwargs = {
        "Bucket": bucket,
        "Key": key,
        "Body": payload,
        "ContentType": "application/json",
        "IfNoneMatch": "*",
    }
    if account_id:
        kwargs["ExpectedBucketOwner"] = account_id
    try:
        s3.put_object(**kwargs)
    except ClientError as exc:
        if exc.response["Error"]["Code"] not in {"PreconditionFailed", "412"}:
            raise
    return key


def observe(jobs, sqs, url, *, s3=None, archive_bucket="", account_id="", sns=None, alert_topic_arn=""):
    report = {"failed": 0, "skipped": 0}
    messages = sqs.receive_message(
        QueueUrl=url, MaxNumberOfMessages=10, WaitTimeSeconds=1, VisibilityTimeout=60
    ).get("Messages", [])
    newly_failed = []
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
            ftype = row.get("failureType") or classify_failure(row.get("errorCode"))
            archive_key = _archive_message(s3, archive_bucket, account_id, row["imageId"], msg, upload, ftype)
            status = jobs.reconcile_registered(
                row["imageId"],
                msg["MessageId"],
                archive_key=archive_key,
                failure_type=ftype,
            )
            if status == "FAILED":
                report["failed"] += 1
                newly_failed.append({"imageId": row["imageId"], "failureType": ftype})
            else:
                report["skipped"] += 1
    if newly_failed and sns is not None and alert_topic_arn:
        sns.publish(
            TopicArn=alert_topic_arn,
            Subject=f"PixelFlow DLQ Reconciled {len(newly_failed)} Failed Job(s)",
            Message=json.dumps({"reconciledCount": len(newly_failed), "jobs": newly_failed[:10]}),
        )
    return report


def handler(event, context):
    env = os.environ
    jobs = JobStore(
        boto3.client("dynamodb"), env["DYNAMODB_TABLE"], env["INPUT_BUCKET"], env["OUTPUT_BUCKET"], 60
    )
    account_id = ""
    if context and getattr(context, "invoked_function_arn", ""):
        parts = context.invoked_function_arn.split(":")
        if len(parts) >= 5:
            account_id = parts[4]
    archive_bucket = env.get("ARCHIVE_BUCKET", env.get("OUTPUT_BUCKET", ""))
    alert_topic_arn = env.get("ALERT_TOPIC_ARN", "")
    s3 = boto3.client("s3") if archive_bucket else None
    sns = boto3.client("sns") if alert_topic_arn else None
    result = observe(
        jobs,
        boto3.client("sqs"),
        env["DLQ_URL"],
        s3=s3,
        archive_bucket=archive_bucket,
        account_id=account_id,
        sns=sns,
        alert_topic_arn=alert_topic_arn,
    )
    print(result)
    return result
