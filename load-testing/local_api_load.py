"""Controlled local 1,000-image load test for the quota-free API + multi-worker pipeline."""

from __future__ import annotations

import hashlib
import json
import math
import os
import secrets
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import urlsplit

import boto3
from botocore.config import Config
from moto import mock_aws
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.api import Api  # noqa: E402
from backend.contracts import Cursors  # noqa: E402
from backend.jobs import Jobs  # noqa: E402
from backend.monitoring import Monitoring  # noqa: E402
from backend.signing import Transfers  # noqa: E402
from worker.config import ImageConfig  # noqa: E402
from worker.database import JobStore  # noqa: E402
from worker.storage_service import Storage  # noqa: E402
from worker.worker import Worker  # noqa: E402

ISSUER = "https://identity.example.invalid"
AUDIENCE = "local-client"
SOURCE = "local-originals"
OUTPUT = "local-thumbnails"
TABLE = "local-jobs"
REGION = "ap-south-1"
TOTAL_IMAGES = 1000
BATCH_SIZE = 500
CHUNK_SIZE = 25


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    idx = max(0, math.ceil(len(ordered) * pct) - 1)
    return round(ordered[idx], 2)


def make_jpeg() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (800, 600), (42, 128, 196)).save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def api_event(route: str, body: dict | None = None, key: str = "load-test-key-0001") -> dict:
    return {
        "version": "2.0",
        "routeKey": route,
        "pathParameters": None,
        "queryStringParameters": None,
        "requestContext": {
            "authorizer": {
                "jwt": {
                    "claims": {"sub": "demo-user", "iss": ISSUER, "aud": AUDIENCE, "exp": "4102444800"},
                    "scopes": ["pixelflow/images"],
                }
            }
        },
        "headers": {"idempotency-key": key, "content-type": "application/json"},
        "body": None if body is None else json.dumps(body),
    }


def run_load_test(total: int = TOTAL_IMAGES) -> dict:
    for var in ("AWS_PROFILE", "AWS_DEFAULT_PROFILE", "AWS_ENDPOINT_URL"):
        os.environ.pop(var, None)
    os.environ["AWS_EC2_METADATA_DISABLED"] = "true"
    os.environ.pop("ECS_AGENT_URI", None)
    os.environ["DEMO_PROCESSING_DELAY"] = "0"

    sample = make_jpeg()
    sha = hashlib.sha256(sample).hexdigest()

    with mock_aws():
        session = boto3.Session(region_name=REGION)
        db = session.client("dynamodb")
        db.create_table(
            TableName=TABLE,
            BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "imageId", "KeyType": "HASH"}],
            AttributeDefinitions=[
                {"AttributeName": k, "AttributeType": "S"}
                for k in ("imageId", "batchId", "ownerId", "createdOrder")
            ],
            GlobalSecondaryIndexes=[
                {
                    "IndexName": "batchId-index",
                    "Projection": {"ProjectionType": "ALL"},
                    "KeySchema": [{"AttributeName": "batchId", "KeyType": "HASH"}],
                },
                {
                    "IndexName": "owner-created-index",
                    "Projection": {"ProjectionType": "ALL"},
                    "KeySchema": [
                        {"AttributeName": "ownerId", "KeyType": "HASH"},
                        {"AttributeName": "createdOrder", "KeyType": "RANGE"},
                    ],
                },
            ],
        )
        s3 = session.client("s3", config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}))
        for bucket in (SOURCE, OUTPUT):
            s3.create_bucket(Bucket=bucket, CreateBucketConfiguration={"LocationConstraint": REGION})
        sqs = session.client("sqs")
        dlq_url = sqs.create_queue(QueueName="local-dlq")["QueueUrl"]
        dlq_arn = sqs.get_queue_attributes(QueueUrl=dlq_url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
        queue_url = sqs.create_queue(
            QueueName="local-jobs",
            Attributes={
                "VisibilityTimeout": "120",
                "ReceiveMessageWaitTimeSeconds": "1",
                "RedrivePolicy": json.dumps({"deadLetterTargetArn": dlq_arn, "maxReceiveCount": 3}),
            },
        )["QueueUrl"]

        monitoring = Monitoring(sqs, Mock(), Mock(), queue_url, dlq_url, "cluster", "service", "dev")
        monitoring.ecs.describe_services.return_value = {
            "services": [{"desiredCount": 1, "runningCount": 1, "pendingCount": 0}]
        }
        jobs = Jobs(db, TABLE, SOURCE, Cursors(secrets.token_bytes(32)), daily_limit=0)
        transfers = Transfers(s3, SOURCE, OUTPUT)
        api = Api(jobs, transfers, monitoring, ISSUER, AUDIENCE, admission=True, clock=time.time)

        reserve_latencies: list[float] = []
        upload_latencies: list[float] = []
        errors = 0
        tickets: list[dict] = []
        batch_ids: list[str] = []

        t0 = time.perf_counter()
        # Reserve across multiple batches (500 + 500 = 1,000), 25 images per chunk with bounded concurrency.
        lock = threading.Lock()

        def reserve_chunk(batch_idx: int, chunk_idx: int, count: int, batch_id: str | None) -> list[dict]:
            files = [
                {
                    "filename": f"img-{batch_idx}-{chunk_idx}-{i}.jpg",
                    "contentType": "image/jpeg",
                    "size": len(sample),
                    "sha256": sha,
                }
                for i in range(count)
            ]
            payload: dict = {"files": files}
            if batch_id:
                payload["batchId"] = batch_id
            req = api_event("POST /uploads/batch", payload, key=f"load-b{batch_idx}-c{chunk_idx:03d}-key")
            s = time.perf_counter()
            with lock:
                res = api.handle(req)
            elapsed = (time.perf_counter() - s) * 1000
            if res["statusCode"] != 201:
                raise RuntimeError(f"Reservation failed: {res['statusCode']} {res['body']}")
            with lock:
                reserve_latencies.append(elapsed)
            return json.loads(res["body"])

        num_batches = math.ceil(total / BATCH_SIZE)
        for b in range(num_batches):
            remaining = min(BATCH_SIZE, total - b * BATCH_SIZE)
            chunk_sizes = [
                min(CHUNK_SIZE, remaining - offset) for offset in range(0, remaining, CHUNK_SIZE)
            ]
            first = reserve_chunk(b, 0, chunk_sizes[0], None)
            group_id = first["batchId"]
            batch_ids.append(group_id)
            tickets.extend(first["items"])
            with ThreadPoolExecutor(max_workers=2) as pool:
                futs = [
                    pool.submit(reserve_chunk, b, c + 1, sz, group_id)
                    for c, sz in enumerate(chunk_sizes[1:])
                ]
                for fut in futs:
                    tickets.extend(fut.result()["items"])

        t_reserved = time.perf_counter()

        def upload_one(ticket: dict) -> None:
            key = urlsplit(ticket["upload"]["url"]).path[1:]
            s = time.perf_counter()
            obj = s3.put_object(Bucket=SOURCE, Key=key, Body=sample, ContentType="image/jpeg")
            etag = obj["ETag"].strip('"')
            sqs.send_message(
                QueueUrl=queue_url,
                MessageBody=json.dumps(
                    {
                        "Records": [
                            {
                                "eventSource": "aws:s3",
                                "eventName": "ObjectCreated:Put",
                                "eventTime": datetime.now(UTC).isoformat(),
                                "s3": {
                                    "bucket": {"name": SOURCE},
                                    "object": {"key": key, "size": len(sample), "eTag": etag},
                                },
                            }
                        ]
                    }
                ),
            )
            with lock:
                upload_latencies.append((time.perf_counter() - s) * 1000)

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(upload_one, tickets))

        t_uploaded = time.perf_counter()
        peak_queue = int(
            sqs.get_queue_attributes(QueueUrl=queue_url, AttributeNames=["ApproximateNumberOfMessages"])[
                "Attributes"
            ]["ApproximateNumberOfMessages"]
        )

        # Simulate scaled ECS Fargate fleet (5 workers draining the queue concurrently).
        processed_by: Counter[str] = Counter()
        stop = threading.Event()
        worker_count = 5 if peak_queue >= 501 else 1

        def run_worker(wid: int) -> None:
            store = JobStore(db, TABLE, SOURCE, OUTPUT, 60)
            storage = Storage(s3, SOURCE, OUTPUT, "123456789012")
            w = Worker(sqs, queue_url, storage, ImageConfig(), store, 120)
            while not stop.is_set():
                resp = sqs.receive_message(
                    QueueUrl=queue_url,
                    MaxNumberOfMessages=1,
                    WaitTimeSeconds=1,
                    MessageSystemAttributeNames=["ApproximateReceiveCount"],
                )
                msgs = resp.get("Messages", [])
                if not msgs:
                    return
                ok = w.handle(msgs[0])
                with lock:
                    if ok:
                        processed_by[f"worker-{wid}"] += 1
                    else:
                        nonlocal errors
                        errors += 1

        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            list(pool.map(run_worker, range(worker_count)))

        t_done = time.perf_counter()

        # Verify DynamoDB & S3 state.
        pag = db.get_paginator("scan")
        rows = [
            item
            for page in pag.paginate(TableName=TABLE)
            for item in page["Items"]
        ]
        completed = [r for r in rows if r.get("status", {}).get("S") == "COMPLETED"]
        quota_rows = [r for r in rows if r["imageId"]["S"].startswith("quota:")]
        thumbs = sum(
            len(p.get("Contents", []))
            for p in s3.get_paginator("list_objects_v2").paginate(Bucket=OUTPUT)
        )

        total_seconds = round(t_done - t0, 3)
        process_seconds = round(t_done - t_uploaded, 3)
        return {
            "totalImages": total,
            "batches": len(batch_ids),
            "batchIds": batch_ids,
            "completedDynamoDB": len(completed),
            "thumbnailsS3": thumbs,
            "quotaRowsCreated": len(quota_rows),
            "errors": errors,
            "peakQueueDepth": peak_queue,
            "simulatedWorkers": worker_count,
            "workersDistribution": dict(processed_by),
            "reserveSeconds": round(t_reserved - t0, 3),
            "uploadSeconds": round(t_uploaded - t_reserved, 3),
            "processingSeconds": process_seconds,
            "totalEndToEndSeconds": total_seconds,
            "processingImagesPerSecond": round(len(completed) / max(process_seconds, 0.001), 2),
            "endToEndImagesPerSecond": round(len(completed) / max(total_seconds, 0.001), 2),
            "reserveP50Ms": percentile(reserve_latencies, 0.50),
            "reserveP95Ms": percentile(reserve_latencies, 0.95),
            "uploadP50Ms": percentile(upload_latencies, 0.50),
            "uploadP95Ms": percentile(upload_latencies, 0.95),
        }


if __name__ == "__main__":
    print(json.dumps(run_load_test(), indent=2))
