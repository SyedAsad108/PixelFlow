"""Unit tests for PixelFlow 2.0 multi-variant transforms, EXIF handling, telemetry and crash recovery."""

import json
import logging
from io import BytesIO

import boto3
from moto import mock_aws
from PIL import Image

from worker.config import ImageConfig, parse_transform
from worker.database import JobStore
from worker.errors import ImageValidationError, classify_failure
from worker.heartbeat import Heartbeat
from worker.image_processor import process_image
from worker.queue_service import Upload
from worker.storage_service import Storage, image_id, variant_key
from worker.worker import Worker


def _rgba_png(size=(640, 480)) -> bytes:
    img = Image.new("RGBA", size, (25, 130, 210, 128))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _exif_jpeg(size=(800, 500)) -> bytes:
    img = Image.new("RGB", size, (210, 60, 40))
    exif = Image.Exif()
    exif[0x010F] = "PixelFlowCamera"
    exif[0x0112] = 6  # Orientation rotate 270
    buf = BytesIO()
    img.save(buf, format="JPEG", exif=exif, quality=92)
    return buf.getvalue()


def test_multi_variant_generation_and_crop_contain():
    data = _rgba_png((900, 450))
    spec = parse_transform(
        {"formats": ["JPEG", "PNG", "WEBP"], "sizes": [150, 400], "quality": 80, "resizeMode": "crop"},
        ImageConfig(),
    )
    result = process_image(data, ImageConfig(), transform=spec)
    assert len(result.variants) == 6
    by_id = {v.variant_id: v for v in result.variants}
    assert by_id["jpeg-150"].width == 150 and by_id["jpeg-150"].height == 150
    assert by_id["png-400"].content_type == "image/png"
    assert by_id["webp-400"].content_type == "image/webp"
    with Image.open(BytesIO(by_id["png-400"].bytes_data)) as png_out:
        assert png_out.mode == "RGBA"
    with Image.open(BytesIO(by_id["jpeg-400"].bytes_data)) as jpg_out:
        assert jpg_out.mode == "RGB"
    assert result.metadata["savedBytes"] >= 0


def test_exif_stripping_and_optional_preservation():
    raw = _exif_jpeg()
    stripped = process_image(
        raw,
        ImageConfig(),
        transform={"formats": ["JPEG"], "sizes": [300], "stripMetadata": True},
    )
    with Image.open(BytesIO(stripped.thumbnail)) as thumb:
        # Orientation 6 rotated 800x500 -> portrait thumbnail, and camera tag removed.
        assert thumb.height > thumb.width
        assert 0x010F not in thumb.getexif()

    kept = process_image(
        raw,
        ImageConfig(),
        transform={"formats": ["JPEG"], "sizes": [300], "stripMetadata": False},
    )
    with Image.open(BytesIO(kept.thumbnail)) as thumb_kept:
        assert 0x010F in thumb_kept.getexif()


def test_invalid_transform_and_failure_classification():
    try:
        parse_transform({"formats": ["GIF"], "sizes": [300]}, ImageConfig())
    except ImageValidationError as exc:
        assert exc.code == "INVALID_TRANSFORM"
    else:
        raise AssertionError("Expected ImageValidationError")

    try:
        parse_transform({"formats": ["JPEG"], "sizes": [99999]}, ImageConfig())
    except ImageValidationError as exc:
        assert exc.code == "INVALID_TRANSFORM"
    else:
        raise AssertionError("Expected ImageValidationError")

    assert classify_failure("INVALID_IMAGE") == "PERMANENT"
    assert classify_failure("PIXEL_LIMIT") == "PERMANENT"
    assert classify_failure("S3Timeout") == "OPERATIONAL"
    assert classify_failure(None) == "OPERATIONAL"


def test_partial_output_crash_recovery_reuses_identical_s3_variants(caplog):
    caplog.set_level(logging.INFO, logger="pixelflow")
    key = "uploads/batch0001/photo.png"
    identity = image_id(key)
    raw = _rgba_png((640, 480))
    transform = {"formats": ["JPEG", "WEBP"], "sizes": [150, 400], "quality": 85, "resizeMode": "contain"}

    with mock_aws():
        session = boto3.Session(region_name="ap-south-1")
        account = session.client("sts").get_caller_identity()["Account"]
        s3 = session.client("s3")
        s3.create_bucket(Bucket="in-b", CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
        s3.create_bucket(Bucket="out-b", CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
        put_res = s3.put_object(Bucket="in-b", Key=key, Body=raw, ContentType="image/png")
        etag = put_res["ETag"].strip('"')

        db = session.client("dynamodb")
        db.create_table(
            TableName="jobs-tbl",
            BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "imageId", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "imageId", "KeyType": "STRING"}]
            if False
            else [{"AttributeName": "imageId", "AttributeType": "S"}],
        )
        # Seed pre-registered item with API transform & one partial variant pre-written before crash.
        rendered = process_image(raw, ImageConfig(), transform=transform)
        pre_written = rendered.variants[0]
        pre_key = variant_key(key, pre_written.variant_id, pre_written.extension)
        storage = Storage(s3, "in-b", "out-b", account)
        assert storage.upload_variant(pre_key, pre_written.bytes_data, pre_written.content_type) is False

        store = JobStore(db, "jobs-tbl", "in-b", "out-b", lease_seconds=5)
        db.put_item(
            TableName="jobs-tbl",
            Item={
                "imageId": {"S": identity},
                "batchId": {"S": "batch0001"},
                "originalBucket": {"S": "in-b"},
                "originalKey": {"S": key},
                "status": {"S": "PROCESSING"},
                "attempts": {"N": "1"},
                "leaseUntil": {"N": "1"},  # Already expired simulated crashed worker!
                "correlationId": {"S": "corr-1234"},
                "transform": {
                    "M": {
                        "formats": {"L": [{"S": "JPEG"}, {"S": "WEBP"}]},
                        "sizes": {"L": [{"N": "150"}, {"N": "400"}]},
                        "quality": {"N": "85"},
                        "resizeMode": {"S": "contain"},
                        "stripMetadata": {"BOOL": True},
                    }
                },
            },
        )
        sqs = session.client("sqs")
        q_url = sqs.create_queue(QueueName="jobs-q")["QueueUrl"]
        worker = Worker(sqs, q_url, storage, ImageConfig(), store, visibility=60)
        hb = Heartbeat(store, sqs, q_url, "rcpt", 60)
        ok = worker.process_record(
            Upload(key, etag, "2026-12-14T10:00:00Z", len(raw)),
            {"messageId": "msg-recovery", "attempt": 2},
            hb,
        )
        assert ok is True
        saved = store.get(identity)
        assert saved["status"] == "COMPLETED"
        assert len(saved["variants"]) == 4
        events = [json.loads(r.message) for r in caplog.records if r.name == "pixelflow"]
        names = [e["event"] for e in events]
        assert "lease_recovered" in names
        assert "variant_reused" in names
        written = next(e for e in events if e["event"] == "thumbnail_written")
        assert written["correlationId"] == "corr-1234"
        assert written["reusedVariants"] == 1
        assert written["variantCount"] == 4
