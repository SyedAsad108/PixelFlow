import base64
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from worker.database import encode
from worker.storage_service import image_id

from .conftest import BATCH, DETAIL, OUTPUT, PROGRESS, SINGLE, SOURCE, TABLE, THUMB, event, file


def test_signed_reservation_and_replay(app):
    req = file(name="नमस्ते 50% + #.jpg")
    result = app.call(SINGLE, req, expected=201)
    transfer = result["upload"]
    parsed = urlsplit(transfer["url"])
    query = parse_qs(parsed.query)
    assert parsed.hostname == f"{SOURCE}.s3.ap-south-1.amazonaws.com"
    assert query["X-Amz-Expires"] == ["300"]
    assert query["X-Amz-Algorithm"] == ["AWS4-HMAC-SHA256"]
    assert query["X-Amz-SignedHeaders"] == [
        "content-length;content-type;host;if-none-match;x-amz-checksum-sha256"
    ]
    assert transfer["headers"]["If-None-Match"] == "*"
    assert (
        transfer["headers"]["x-amz-checksum-sha256"]
        == base64.b64encode(bytes.fromhex(req["sha256"])).decode()
    )
    assert transfer["contentLength"] == 3
    row = app.jobs.get(result["imageId"])
    assert row["originalKey"] == parsed.path[1:]
    assert row["imageId"] == image_id(parsed.path[1:])
    assert row["originalKey"].startswith(f"uploads/{result['batchId']}/")
    assert row["filename"] == req["filename"] and row["status"] == "PENDING"
    assert "X-Amz" not in str(app.db.scan(TableName=TABLE))
    app.now.value += 330
    assert app.call("POST /uploads", req)["imageId"] == row["imageId"]
    app.call(SINGLE, file(b"other"), expected=409)
    app.now.value += 3600
    assert app.call(SINGLE, req)["upload"] is None
    assert app.call(DETAIL, path={"imageId": row["imageId"]})["uploadWindowClosed"]
    assert app.call("GET /images")["items"][0]["filename"] == req["filename"]


def test_batch_append_owner_and_retry(app):
    data = {"files": [file()] * 25}
    first = app.call(BATCH, data, expected=201)
    group = first["batchId"]
    assert len(set(i["imageId"] for i in first["items"])) == 25
    again = app.call(BATCH, data)
    assert [i["imageId"] for i in again["items"]] == [i["imageId"] for i in first["items"]]
    chunk = {"batchId": group, "files": [file()]}
    app.call(BATCH, chunk, user="bob", expected=404)
    app.call(PROGRESS, user="bob", path={"batchId": group}, expected=404)
    app.call(BATCH, chunk, key="second-request-02", expected=201)
    progress = app.call(PROGRESS, path={"batchId": group})
    assert progress["total"] == progress["counts"]["PENDING"] == 26
    assert progress["completionPercent"] == progress["notIndexed"] == 0


def test_demo_multiple_batches_have_no_daily_limit(app):
    app.jobs.daily_limit = 0
    job_ids = set()
    for group in range(5):
        data = {"files": [file()] * 25}
        key = f"demo-batch-request-{group}"
        first = app.call(BATCH, data, key=key, expected=201)
        ids = [item["imageId"] for item in first["items"]]
        job_ids.update(ids)
        again = app.call(BATCH, data, key=key)
        assert [item["imageId"] for item in again["items"]] == ids
        assert app.call(PROGRESS, path={"batchId": first["batchId"]})["total"] == 25
    assert len(job_ids) == 125
    assert not any(row["imageId"]["S"].startswith("quota:") for row in app.db.scan(TableName=TABLE)["Items"])


@pytest.mark.parametrize("daily_limit", [0, 2])
def test_batch_overflow_and_quota_roll_back(app, daily_limit):
    result = app.call(SINGLE, file(), expected=201)
    group = result["batchId"]
    app.db.update_item(
        TableName=TABLE,
        Key=encode({"imageId": "batch:" + group}),
        UpdateExpression="SET jobCount = :n",
        ExpressionAttributeValues=encode({":n": 10000}),
    )
    assert app.call(PROGRESS, path={"batchId": group})["notIndexed"] == 9999
    app.jobs.daily_limit = daily_limit
    app.call(BATCH, {"files": [file()], "batchId": group}, key="client-request-002", expected=409)
    app.call(SINGLE, file(), key="client-request-003", expected=201)
    if not daily_limit:
        app.call(SINGLE, file(), key="client-request-004", expected=201)
        return
    app.call(SINGLE, file(), key="client-request-004", expected=429)
    denied = app.api.handle(event(SINGLE, file(), key="client-request-004"))
    assert denied["headers"]["retry-after"] == str(18 * 3600)
    app.call(SINGLE, file(), expected=429)
    assert len(app.call("GET /images")["items"]) == 2
    app.now.value += 86400
    app.call(SINGLE, file(), key="client-request-004", expected=201)


@pytest.mark.parametrize(
    "field,value,status",
    [
        ("size", True, 400),
        ("size", 0, 400),
        ("size", 1.5, 400),
        ("size", 26214401, 413),
        ("contentType", "text/html", 400),
        ("contentType", "image/png", 400),
        ("filename", "x/evil.jpg", 400),
        ("filename", "a\\b.jpg", 400),
        ("filename", "invalid\x00.jpg", 400),
        ("filename", "p\u202egpj.jpg", 400),
        ("filename", "\ud800.jpg", 400),
        ("filename", "abc", 400),
        ("filename", ".jpg", 400),
        ("sha256", "bad", 400),
        ("ownerId", "bob", 400),
        ("originalBucket", OUTPUT, 400),
    ],
)
def test_reject_input_before_writes(app, field, value, status):
    app.call(SINGLE, {**file(), field: value}, expected=status)
    app.monitor.ecs.describe_services.assert_not_called()
    assert app.db.scan(TableName=TABLE)["Count"] == 0


@pytest.mark.parametrize(
    "data",
    [
        {"files": []},
        {"files": [file()] * 51},
        {"files": [file(), {}]},
        {"files": [file()], "batchId": "bad"},
        {"files": "bad"},
    ],
)
def test_reject_batch(app, data):
    app.call(BATCH, data, expected=400)
    assert app.db.scan(TableName=TABLE)["Count"] == 0


def test_validation_http(app):
    req = event(SINGLE, file())
    req["body"] = '{"filename": "a", "filename": "b"}'
    assert app.api.handle(req)["statusCode"] == 400
    req["body"] = "{"
    assert app.api.handle(req)["statusCode"] == 400
    req.update(isBase64Encoded=True, body="!bad")
    assert app.api.handle(req)["statusCode"] == 400
    req["body"] = base64.b64encode(json.dumps(file()).encode()).decode()
    assert app.api.handle(req)["statusCode"] == 201
    req["headers"]["content-type"] = "image/jpeg"
    assert app.api.handle(req)["statusCode"] == 415
    app.call(SINGLE, file(), key="short", expected=400)
    app.call(DETAIL, path={"imageId": "batch:123"}, expected=404)
    app.call(THUMB, path={"imageId": "0" * 64}, expected=404)
    app.call("GET /unknown", expected=404)


def test_max_size_and_matching_types(app):
    for name, mime in [("a.webp", "image/webp"), ("a.PNG", "image/png"), ("a.jpeg", "image/jpeg")]:
        data = dict(file(name=name, mime=mime), size=26214400)
        app.call(SINGLE, data, key="client-request-" + name.split(".")[1], expected=201)


def test_confirm_uploads_separates_reserved_uploaded_failed_and_replays_safely(app):
    res = app.call(BATCH, {"files": [file()] * 4}, expected=201)
    group = res["batchId"]
    ids = [item["imageId"] for item in res["items"]]
    initial = app.call(PROGRESS, path={"batchId": group})
    assert initial["accepted"] == 4
    assert initial["uploaded"] == 0
    assert initial["awaitingUpload"] == 4
    assert initial["queued"] == 0
    assert initial["processing"] == 0
    assert initial["completed"] == 0
    assert initial["remaining"] == 4

    confirmed = app.call(
        "POST /batches/{batchId}",
        {"uploadedIds": ids[:2], "failedIds": [ids[2]]},
        key="confirm-batch-0001",
        path={"batchId": group},
    )
    assert confirmed["uploaded"] == 2
    assert confirmed["queued"] == 2
    assert confirmed["awaitingUpload"] == 1
    assert confirmed["failed"] == 1
    assert confirmed["counts"]["UPLOAD_FAILED"] == 1
    assert confirmed["completed"] == 0
    assert confirmed["remaining"] == 3

    # Replaying confirmation and attempting to mark an already-uploaded item failed must not regress state.
    replayed = app.call(
        "POST /batches/{batchId}",
        {"uploadedIds": ids[:2]},
        key="confirm-batch-0002",
        path={"batchId": group},
    )
    assert replayed["uploaded"] == 2
    refused_overwrite = app.call(
        "POST /batches/{batchId}",
        {"failedIds": [ids[0], ids[2]]},
        key="confirm-batch-0003",
        path={"batchId": group},
    )
    assert refused_overwrite["uploaded"] == 2
    assert refused_overwrite["failed"] == 1
    app.call(
        "POST /batches/{batchId}",
        {"uploadedIds": [ids[0]]},
        user="bob",
        path={"batchId": group},
        expected=404,
    )
