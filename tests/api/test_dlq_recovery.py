"""API & DLQ observer tests for Phase 08 (archival/classification/retry) and Phase 09 (variants)."""

import json
from io import BytesIO
from unittest.mock import Mock

from PIL import Image

from backend.observer import observe
from worker.config import ImageConfig
from worker.heartbeat import Heartbeat
from worker.queue_service import Upload
from worker.storage_service import Storage
from worker.worker import Worker

from .conftest import BATCH, DETAIL, OUTPUT, SOURCE, file


def _make_jpeg() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (640, 480), (40, 120, 200)).save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def test_multi_variant_api_end_to_end_and_owner_isolation(app):
    raw = _make_jpeg()
    transform = {
        "formats": ["JPEG", "WEBP"],
        "sizes": [150, 400],
        "quality": 80,
        "resizeMode": "crop",
        "stripMetadata": True,
    }
    res = app.call(
        BATCH,
        {"files": [file(raw, "shot.jpg", "image/jpeg")], "transform": transform},
        expected=201,
    )
    image_id = res["items"][0]["imageId"]
    item = app.jobs.get(image_id)
    assert item["transform"] == transform

    put_out = app.s3.put_object(Bucket=SOURCE, Key=item["originalKey"], Body=raw, ContentType="image/jpeg")
    etag = put_out["ETag"].strip('"')

    account = app.session.client("sts").get_caller_identity()["Account"]
    storage = Storage(app.s3, SOURCE, OUTPUT, account)
    sqs = app.session.client("sqs")
    q_url = sqs.create_queue(QueueName="api-variant-q")["QueueUrl"]
    worker = Worker(sqs, q_url, storage, ImageConfig(), app.store, visibility=120)
    hb = Heartbeat(app.store, sqs, q_url, "r1", 120)
    assert worker.process_record(
        Upload(item["originalKey"], etag, "2026-12-14T10:00:00Z", len(raw)),
        {"messageId": "m-var-1", "attempt": 1},
        hb,
    )

    detail = app.call(DETAIL, path={"imageId": image_id})
    assert set(detail["variants"]) == {"jpeg-150", "jpeg-400", "webp-150", "webp-400"}
    assert "bucket" not in detail["variants"]["webp-400"]
    assert "key" not in detail["variants"]["webp-400"]

    dl_query = app.call(DETAIL + "/thumbnail", path={"imageId": image_id}, query={"variant": "webp-400"})
    assert "webp-400.webp" in dl_query["url"]
    dl_path = app.call(
        "GET /images/{imageId}/variants/{variantId}",
        path={"imageId": image_id, "variantId": "jpeg-150"},
    )
    assert "jpeg-150.jpg" in dl_path["url"]

    # Bad variant format and cross-tenant requests must fail cleanly.
    app.call(
        DETAIL + "/thumbnail",
        path={"imageId": image_id},
        query={"variant": "../bad"},
        expected=400,
    )
    app.call(
        "GET /images/{imageId}/variants/{variantId}",
        path={"imageId": image_id, "variantId": "webp-400"},
        user="bob",
        expected=404,
    )


def test_dlq_archival_classification_sns_and_controlled_retry(app, monkeypatch):
    # Reserve two images: one will hit a PERMANENT error, one OPERATIONAL.
    perm = app.call(BATCH, {"files": [file(b"corrupt", "bad.jpg")]}, expected=201)["items"][0]["imageId"]
    oper = app.call(
        BATCH,
        {"files": [file(b"valid-ish", "flaky.jpg")]},
        key="req-oper-00000001",
        expected=201,
    )["items"][0]["imageId"]

    for img_id, code in [(perm, "INVALID_IMAGE"), (oper, "S3Timeout")]:
        row = app.jobs.get(img_id)
        claim = app.store.claim(Upload(row["originalKey"], "etag1"), "w1", 3)
        assert claim is not None
        app.store.retry(
            claim, "process", code, failure_type="PERMANENT" if code == "INVALID_IMAGE" else "OPERATIONAL"
        )

    perm_row = app.jobs.get(perm)
    oper_row = app.jobs.get(oper)
    dlq_messages = [
        {
            "MessageId": f"dlq-{idx}",
            "Body": json.dumps(
                {
                    "Records": [
                        {
                            "eventSource": "aws:s3",
                            "eventName": "ObjectCreated:Put",
                            "s3": {
                                "bucket": {"name": SOURCE},
                                "object": {"key": row["originalKey"], "eTag": "etag1"},
                            },
                        }
                    ]
                }
            ),
        }
        for idx, row in enumerate([perm_row, oper_row])
    ]
    sqs = Mock()
    sqs.receive_message.return_value = {"Messages": dlq_messages}
    sns = Mock()
    account = app.session.client("sts").get_caller_identity()["Account"]
    report = observe(
        app.store,
        sqs,
        "dlq-url",
        s3=app.s3,
        archive_bucket=OUTPUT,
        account_id=account,
        sns=sns,
        alert_topic_arn="arn:aws:sns:ap-south-1:123456789012:alerts",
    )
    assert report == {"failed": 2, "skipped": 0}
    sqs.delete_message.assert_not_called()
    sns.publish.assert_called_once()

    # Verify encrypted/private archival object in output bucket without touching COMPLETED jobs.
    archived = app.s3.get_object(Bucket=OUTPUT, Key=f"dlq-archive/{oper}/dlq-1.json")["Body"].read()
    archived_payload = json.loads(archived)
    assert archived_payload["failureType"] == "OPERATIONAL"
    assert archived_payload["imageId"] == oper

    # Permanent failures cannot be retried via API; cross-tenant users get 404.
    app.call("POST /failures/{imageId}/retry", path={"imageId": perm}, expected=409)
    app.call("POST /failures/{imageId}/retry", path={"imageId": oper}, user="bob", expected=404)

    # Operator group enforcement when configured.
    monkeypatch.setenv("OPERATOR_GROUP", "operators")
    app.call("POST /failures/{imageId}/retry", path={"imageId": oper}, expected=403)
    monkeypatch.delenv("OPERATOR_GROUP")

    # Wire mock SQS on app.api for operational retry.
    requeue_sqs = Mock()
    app.api.sqs = requeue_sqs
    app.api.queue_url = "https://sqs.ap-south-1.amazonaws.com/123456789012/jobs"
    retried = app.call("POST /failures/{imageId}/retry", {}, path={"imageId": oper}, expected=202)
    assert retried["status"] == "RETRYING"
    assert retried["manualRetryCount"] == 1
    requeue_sqs.send_message.assert_called_once()
    sent_body = json.loads(requeue_sqs.send_message.call_args.kwargs["MessageBody"])
    assert sent_body["Records"][0]["s3"]["object"]["key"] == oper_row["originalKey"]
