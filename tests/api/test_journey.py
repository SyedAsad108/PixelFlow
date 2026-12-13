"""Use real Pillow + worker + boto3 expressions, simulated queues, S3 and DynamoDB."""

import hashlib
import json
from io import BytesIO
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest
from PIL import Image
from botocore.exceptions import ClientError

from worker.config import ImageConfig
from worker.database import encode
from worker.queue_service import Upload
from worker.storage_service import Storage
from worker.worker import Worker

from .conftest import BATCH, DETAIL, OUTPUT, PROGRESS, SINGLE, SOURCE, TABLE, THUMB, file


def process(app, ticket, data, attempts):
    key = urlsplit(ticket["upload"]["url"]).path[1:]
    obj = app.s3.put_object(Bucket=SOURCE, Key=key, Body=data, ContentType="image/jpeg")
    tag = obj["ETag"].strip('"')
    record = {
        "eventSource": "aws:s3",
        "eventName": "ObjectCreated:Put",
        "eventTime": "2026-12-13T06:01:00Z",
        "s3": {"bucket": {"name": SOURCE}, "object": {"key": key, "size": len(data), "eTag": tag}},
    }
    sqs = Mock()
    worker = Worker(
        sqs, "mock", Storage(app.s3, SOURCE, OUTPUT, "123456789012"), ImageConfig(), app.store, 120
    )
    results = []
    for attempt in range(1, attempts + 1):
        results.append(
            worker.handle(
                {
                    "MessageId": "message",
                    "ReceiptHandle": "local",
                    "Body": json.dumps({"Records": [record]}),
                    "Attributes": {"ApproximateReceiveCount": str(attempt)},
                }
            )
        )
    return results, sqs, Upload(key, tag)


def test_reservation_to_worker_to_thumbnail_and_replay(app, monkeypatch):
    monkeypatch.delenv("ECS_AGENT_URI", raising=False)
    monkeypatch.delenv("DEMO_PROCESSING_DELAY", raising=False)
    stream = BytesIO()
    Image.new("RGB", (600, 400), "teal").save(stream, format="JPEG")
    data = stream.getvalue()
    req = file(data, "example.jpg")
    ticket = app.call(SINGLE, req, expected=201)
    path = {"imageId": ticket["imageId"]}
    app.call(THUMB, path=path, expected=409)
    pending = app.jobs.get(ticket["imageId"])
    results, sqs, upload = process(app, ticket, data, 2)
    assert results == [True, True] and sqs.delete_message.call_count == 2
    completed = app.jobs.get(ticket["imageId"])
    assert completed["ownerId"] == pending["ownerId"]
    assert completed["filename"] == "example.jpg"
    assert completed["checksum"] == hashlib.sha256(data).hexdigest()
    job = app.call(DETAIL, path=path)
    assert job["status"] == "COMPLETED" and job["attempts"] == 1
    assert (job["originalWidth"], job["originalHeight"]) == (600, 400)
    assert (job["thumbnailWidth"], job["thumbnailHeight"]) == (300, 200)
    assert job["uploadedAt"] == "2026-12-13T06:01:00Z"
    assert app.call(SINGLE, req)["upload"] is None
    assert not ({"claimToken", "leaseUntil", "ownerId", "thumbnailKey", "workerId"} & job.keys())
    assert app.call(PROGRESS, path={"batchId": job["batchId"]})["completionPercent"] == 100
    result = app.call(THUMB, path=path)
    parsed = urlsplit(result["url"])
    assert parse_qs(parsed.query)["X-Amz-Expires"] == ["120"]
    assert parsed.path == "/thumbnails/" + ticket["imageId"] + ".jpg"
    output = app.s3.get_object(Bucket=OUTPUT, Key=parsed.path[1:])["Body"].read()
    with Image.open(BytesIO(output)) as image:
        image.load()
        assert image.format == "JPEG" and image.size == (300, 200)
    assert app.store.reconcile(upload, "late") == "COMPLETED"
    app.s3.delete_object(Bucket=OUTPUT, Key=parsed.path[1:])
    app.call(THUMB, path=path, expected=410)


def test_corruption_remains_retrying_until_observed_dead_letter(app, monkeypatch):
    monkeypatch.delenv("ECS_AGENT_URI", raising=False)
    ticket = app.call(SINGLE, file(), expected=201)
    path = {"imageId": ticket["imageId"]}
    results, queue, upload = process(app, ticket, b"abc", 3)
    assert not any(results)
    queue.delete_message.assert_not_called()
    assert app.call(DETAIL, path=path)["status"] == "RETRYING"
    assert app.call("GET /failures")["items"] == []
    assert app.store.reconcile(upload, "dead") == "FAILED"
    stored = app.jobs.get(ticket["imageId"])
    assert app.store.reconcile(upload, "duplicate") == "FAILED"
    assert stored == app.jobs.get(ticket["imageId"])
    failure = app.call("GET /failures")["items"][0]
    assert failure["attempts"] == 3 and failure["errorCode"] == "INVALID_IMAGE"
    assert "dlqMessageId" not in failure
    assert app.call("GET /failures", user="bob")["items"] == []
    assert app.call(PROGRESS, path={"batchId": ticket["batchId"]})["counts"]["FAILED"] == 1
    assert app.s3.list_objects_v2(Bucket=OUTPUT)["KeyCount"] == 0


def test_owner_isolation_old_rows_and_cursor_binding(app):
    first = app.call(BATCH, {"files": [file()] * 4}, expected=201)
    bob = app.call(SINGLE, file(), user="bob", expected=201)
    path = {"imageId": bob["imageId"]}
    legacy = app.store.register(Upload("legacy.jpg"))
    app.call(DETAIL, path={"imageId": legacy}, expected=404)
    for route in (DETAIL, THUMB):
        app.call(route, path=path, expected=404)
    query = {"limit": "2"}
    left = app.call("GET /images", query=query)
    cursor = left["nextCursor"]
    right = app.call("GET /images", query={**query, "cursor": cursor})
    assert {r["imageId"] for r in left["items"] + right["items"]} == {r["imageId"] for r in first["items"]}
    app.call("GET /images", user="bob", query={"cursor": cursor}, expected=400)
    app.call("GET /failures", query={"cursor": cursor}, expected=400)
    app.call("GET /images", query={"cursor": "xx" + cursor[2:]}, expected=400)
    app.call("GET /images", query={"limit": "51"}, expected=400)
    app.call("GET /images", query={"ownerId": "bob"}, expected=400)
    app.now.value += 901
    app.call("GET /images", query={"cursor": cursor}, expected=400)


def test_failure_cursor_advances_through_empty_page(app):
    first = app.call(SINGLE, file(), expected=201)
    app.now.value += 1
    app.call(SINGLE, file(), key="client-request-002", expected=201)
    old = app.jobs.get(first["imageId"])
    app.store.reconcile(Upload(old["originalKey"]), "dead")
    page = app.call("GET /failures", query={"limit": "1"})
    assert page["items"] == [] and page["nextCursor"]
    more = app.call("GET /failures", query={"limit": "1", "cursor": page["nextCursor"]})
    assert more["items"][0]["imageId"] == first["imageId"]


def test_signing_confined_to_owned_target(app):
    ticket = app.call(SINGLE, file(), expected=201)
    row = app.jobs.get(ticket["imageId"])
    row.update(status="COMPLETED", thumbnailBucket=OUTPUT, thumbnailKey="thumbnails/someone-else.jpg")
    app.db.put_item(TableName=TABLE, Item=encode(row))
    app.call(THUMB, path={"imageId": row["imageId"]}, expected=409)


@pytest.mark.parametrize("kind", ["unsigned", "forbidden"])
def test_dependency_errors_fail_closed(app, monkeypatch, caplog, kind):
    if kind == "unsigned":
        monkeypatch.setattr(app.s3, "generate_presigned_url", lambda *a, **kw: "https://wrong.invalid")
    else:
        error = ClientError({"Error": {"Code": "AccessDenied", "Message": "do-not-expose"}}, "Query")
        monkeypatch.setattr(app.db, "get_item", Mock(side_effect=error))
    error = app.call(SINGLE, file(), expected=503)
    assert set(error) == {"code"} and "do-not-expose" not in caplog.text


def test_multi_batch_over_100_images_end_to_end_when_quota_disabled(app, monkeypatch):
    monkeypatch.delenv("ECS_AGENT_URI", raising=False)
    monkeypatch.delenv("DEMO_PROCESSING_DELAY", raising=False)
    app.jobs.daily_limit = 0
    stream = BytesIO()
    Image.new("RGB", (600, 400), "navy").save(stream, format="JPEG")
    data = stream.getvalue()

    # Upload 120 images across 2 logical batches (60 + 60, chunked at 25 per API request).
    tickets = []
    batch_ids = []
    for b in range(2):
        group_id = None
        for c, count in enumerate((25, 25, 10)):
            payload = {"files": [file(data, f"b{b}-c{c}-{n}.jpg") for n in range(count)]}
            if group_id:
                payload["batchId"] = group_id
            chunk = app.call(BATCH, payload, key=f"multi-batch-{b}-chunk-{c}", expected=201)
            group_id = chunk["batchId"]
            tickets.extend(chunk["items"])
        batch_ids.append(group_id)

    assert len(tickets) == 120
    assert len({t["imageId"] for t in tickets}) == 120
    assert not any(row["imageId"]["S"].startswith("quota:") for row in app.db.scan(TableName=TABLE)["Items"])

    for ticket in tickets:
        results, sqs, _ = process(app, ticket, data, 1)
        assert results == [True] and sqs.delete_message.call_count == 1

    for group_id in batch_ids:
        progress = app.call(PROGRESS, path={"batchId": group_id})
        assert progress["total"] == 60
        assert progress["counts"]["COMPLETED"] == 60
        assert progress["completionPercent"] == 100

    thumbs = app.s3.list_objects_v2(Bucket=OUTPUT)
    assert thumbs["KeyCount"] == 120
    for ticket in (tickets[0], tickets[-1]):
        dl = app.call(THUMB, path={"imageId": ticket["imageId"]})
        assert urlsplit(dl["url"]).path == f"/thumbnails/{ticket['imageId']}.jpg"


def test_current_batch_reconciles_partial_retry_duplicate_dlq_without_mixing_lifetime(app, monkeypatch):
    monkeypatch.delenv("ECS_AGENT_URI", raising=False)
    monkeypatch.delenv("DEMO_PROCESSING_DELAY", raising=False)
    app.jobs.daily_limit = 0
    stream = BytesIO()
    Image.new("RGB", (600, 400), "teal").save(stream, format="JPEG")
    valid_bytes = stream.getvalue()

    # Create a completed historical batch first so lifetime totals != current batch totals.
    hist = app.call(
        BATCH,
        {"files": [file(valid_bytes, f"hist-{i}.jpg") for i in range(3)]},
        key="hist-batch-key-0001",
        expected=201,
    )
    for t in hist["items"]:
        res, _, _ = process(app, t, valid_bytes, 1)
        assert res == [True]

    # Now reserve a 4-image current batch: 1 completed (with duplicate delivery), 1 retrying -> DLQ failed, 1 awaitingUpload, 1 UPLOAD_FAILED.
    cur = app.call(
        BATCH,
        {
            "files": [
                file(valid_bytes, "ok.jpg"),
                file(b"bad", "bad.jpg"),
                file(valid_bytes, "pending.jpg"),
                file(valid_bytes, "err.jpg"),
            ]
        },
        key="cur-batch-key-0001",
        expected=201,
    )
    bid = cur["batchId"]
    ok_ticket, bad_ticket, pending_ticket, err_ticket = cur["items"]

    app.call(
        "POST /batches/{batchId}",
        {"uploadedIds": [ok_ticket["imageId"], bad_ticket["imageId"]], "failedIds": [err_ticket["imageId"]]},
        path={"batchId": bid},
    )
    # Complete ok_ticket twice (duplicate SQS event) -> still counts as 1 completed.
    res_ok, sqs_ok, _ = process(app, ok_ticket, valid_bytes, 2)
    assert res_ok == [True, True] and sqs_ok.delete_message.call_count == 2
    # Fail bad_ticket twice -> RETRYING without inflating failed count yet.
    res_bad, sqs_bad, bad_upload = process(app, bad_ticket, b"bad", 2)
    assert res_bad == [False, False] and sqs_bad.delete_message.assert_not_called() is None

    mid = app.call(PROGRESS, path={"batchId": bid})
    assert mid["accepted"] == 4
    assert mid["uploaded"] == 2
    assert mid["awaitingUpload"] == 1
    assert mid["queued"] == 0
    assert mid["processing"] == 1
    assert mid["completed"] == 1
    assert mid["failed"] == 1
    assert mid["remaining"] == 2
    assert mid["counts"]["RETRYING"] == 1

    # DLQ redrive observation marks bad_ticket FAILED once even on duplicate reconcile calls.
    assert app.store.reconcile(bad_upload, "dlq-1") == "FAILED"
    assert app.store.reconcile(bad_upload, "dlq-dup") == "FAILED"

    end = app.call(PROGRESS, path={"batchId": bid})
    assert end["completed"] == 1
    assert end["failed"] == 2
    assert end["processing"] == 0
    assert end["remaining"] == 1

    page = app.call("GET /images")
    ws = page["workspace"]
    assert ws["total"] == 7
    assert ws["uploaded"] == 5
    assert ws["awaitingUpload"] == 1
    assert ws["completed"] == 4
    assert ws["failed"] == 2

    failures = app.call("GET /failures")
    assert {item["imageId"]: item["status"] for item in failures["items"]} == {
        bad_ticket["imageId"]: "FAILED",
        err_ticket["imageId"]: "UPLOAD_FAILED",
    }
    assert ws["processing"] == 0
    assert ws["remaining"] == 1
