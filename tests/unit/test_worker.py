import json
import logging
from io import BytesIO
from threading import Event
from unittest.mock import Mock
from urllib.parse import quote_plus

import pytest
from botocore.exceptions import ClientError
from PIL import Image

from worker.config import ImageConfig
from worker.queue_service import InvalidEvent, parse_uploads
from worker.storage_service import Storage, thumbnail_key
from worker.worker import Worker

ACCOUNT = "123456789012"
URL = f"https://sqs.ap-south-1.amazonaws.com/{ACCOUNT}/jobs"


def record(key="uploads/one.jpg"):
    return {
        "eventSource": "aws:s3",
        "eventName": "ObjectCreated:Put",
        "s3": {
            "bucket": {"name": "source"},
            "object": {"key": quote_plus(key), "eTag": "abc123"},
        },
    }


def message(*records):
    return {
        "Body": json.dumps({"Records": list(records)}),
        "MessageId": "message-id",
        "ReceiptHandle": "private-handle",
        "Attributes": {"ApproximateReceiveCount": "2"},
    }


def jpeg():
    buffer = BytesIO()
    Image.new("RGB", (600, 400), "purple").save(buffer, "JPEG")
    return buffer.getvalue()


def response(data):
    return {"ContentLength": len(data), "Body": BytesIO(data)}


def denied():
    return ClientError({"Error": {"Code": "AccessDenied", "Message": "private-info"}}, "AWS")


@pytest.fixture
def worker():
    return Worker(
        Mock(), URL, Storage(Mock(), "source", "target", ACCOUNT), ImageConfig(), Mock(lease_seconds=60), 120
    )


def test_multiple_records_worker_order(worker, caplog):
    keys = ["uploads/नमस्ते 50% + #.jpg", "other/नमस्ते 50% + #.jpg"]
    s3 = worker.storage.s3
    stack = Mock()
    stack.attach_mock(s3, "s3")
    stack.attach_mock(worker.sqs, "sqs")
    streams = [response(jpeg()), response(jpeg())]
    s3.get_object.side_effect = streams
    with caplog.at_level(logging.INFO, logger="pixelflow"):
        assert worker.handle(message(*(record(k) for k in keys)))
    assert [call[0] for call in stack.mock_calls] == [
        "s3.get_object",
        "s3.put_object",
        "s3.get_object",
        "s3.put_object",
        "sqs.delete_message",
    ]
    for index, key in enumerate(keys):
        assert streams[index]["Body"].closed
        assert s3.get_object.call_args_list[index].kwargs == {
            "Bucket": "source",
            "Key": key,
            "IfMatch": '"abc123"',
            "ExpectedBucketOwner": ACCOUNT,
        }
        output = s3.put_object.call_args_list[index].kwargs
        assert output["Key"] == thumbnail_key(key)
        assert output["Bucket"] == "target" and output["ContentType"] == "image/jpeg"
        assert output["ExpectedBucketOwner"] == ACCOUNT
        with Image.open(BytesIO(output["Body"])) as thumb:
            thumb.load()
            assert thumb.format == "JPEG" and thumb.size == (300, 200)
    assert thumbnail_key(keys[0]) != thumbnail_key(keys[1])
    worker.sqs.delete_message.assert_called_once_with(QueueUrl=URL, ReceiptHandle="private-handle")
    logs = [json.loads(r.message) for r in caplog.records]
    assert [entry["event"] for entry in logs] == ["thumbnail_written", "thumbnail_written", "acknowledged"]
    assert logs[-1]["attempt"] == 2 and logs[-1]["records"] == 2
    assert "private-handle" not in caplog.text and "uploads/" not in caplog.text


@pytest.mark.parametrize(
    "body",
    [
        "not json",
        "[]",
        "{}",
        '{"Records":[]}',
        '{"Records":[null]}',
        '{"Event":"s3:TestEvent","Bucket":"foreign"}',
        '{"Event":"s3:TestEvent","Bucket":"source","Records":[]}',
        message({**record(), "eventName": "ObjectRemoved:Delete"})["Body"],
        message({**record(), "eventSource": "aws:sns"})["Body"],
        message(record(), {"s3": {}})["Body"],
        message(record(""))["Body"],
        message(record())["Body"].replace("one.jpg", "%FF"),
        message(record())["Body"].replace("one.jpg", "%2G"),
        message(record())["Body"].replace("source", "other"),
        message(record())["Body"].replace("abc123", "bad tag"),
    ],
)
def test_malformed_not_acknowledged(worker, body):
    assert not worker.handle({**message(), "Body": body})
    worker.storage.s3.get_object.assert_not_called()
    worker.sqs.delete_message.assert_not_called()


def test_test_event(worker):
    probe = json.dumps({"Event": "s3:TestEvent", "Bucket": "source"})
    assert worker.handle({**message(), "Body": probe})
    worker.storage.s3.get_object.assert_not_called()
    worker.sqs.delete_message.assert_called_once()


def test_restrict_prefix():
    with pytest.raises(InvalidEvent):
        parse_uploads(message(record())["Body"], "source", "other/")


def test_corruption_does_not_skip_other_records(worker, caplog):
    worker.storage.s3.get_object.side_effect = [response(b"not an image"), response(jpeg())]
    assert not worker.handle(message(record("bad"), record("good")))
    assert "INVALID_IMAGE" in caplog.text
    assert worker.storage.s3.put_object.call_args.kwargs["Key"] == thumbnail_key("good")
    worker.sqs.delete_message.assert_not_called()


@pytest.mark.parametrize("stage", ["get_object", "put_object", "delete_message"])
def test_aws_failures(worker, stage, caplog):
    s3 = worker.storage.s3
    s3.get_object.return_value = response(jpeg())
    client = worker.sqs if stage == "delete_message" else s3
    getattr(client, stage).side_effect = denied()
    assert not worker.handle(message(record()))
    assert "AccessDenied" in caplog.text and "private-info" not in caplog.text
    if stage != "delete_message":
        worker.sqs.delete_message.assert_not_called()


@pytest.mark.parametrize("length", [99_999_999, 100])
def test_oversized_or_incomplete(worker, length):
    stream = BytesIO(b"x")
    worker.storage.s3.get_object.return_value = {"Body": stream, "ContentLength": length}
    assert not worker.handle(message(record()))
    assert stream.closed
    worker.storage.s3.put_object.assert_not_called()
    worker.sqs.delete_message.assert_not_called()


def test_redelivery_same_destination(worker):
    worker.storage.s3.get_object.side_effect = [response(jpeg()), response(jpeg())]
    for _ in range(2):
        assert worker.handle(message(record()))
    writes = worker.storage.s3.put_object.call_args_list
    assert writes[0] == writes[1]


def test_poll_once(worker):
    worker.sqs.receive_message.return_value = {}
    assert worker.run(Event(), once=True) == 0
    worker.sqs.receive_message.assert_called_once_with(
        QueueUrl=URL,
        WaitTimeSeconds=20,
        MaxNumberOfMessages=1,
        MessageSystemAttributeNames=["ApproximateReceiveCount"],
    )


def test_protection_burst_and_expiry(monkeypatch):
    from worker.protection import TaskProtection
    from worker import protection

    clock = Mock(side_effect=[0, 1, 60, 70, 80])
    monkeypatch.setattr(protection.time, "monotonic", clock)
    guard = TaskProtection("http://agent", Mock())
    guard.http = Mock()
    guard.http.open.side_effect = [
        BytesIO(json.dumps({"protection": {"ProtectionEnabled": v}}).encode()) for v in (True, True, False)
    ]
    for busy in (True, True, True, False, False):
        guard.set_busy(busy)
    payloads = [json.loads(c.args[0].data) for c in guard.http.open.call_args_list]
    assert payloads == [{"ProtectionEnabled": True, "ExpiresInMinutes": 3}] * 2 + [
        {"ProtectionEnabled": False}
    ]
    assert not guard.active


def test_agent_outage_rate_limited():
    from worker.protection import TaskProtection

    guard = TaskProtection("http://agent", Mock())
    guard.http = Mock()
    guard.http.open.side_effect = TimeoutError()
    guard.set_busy(True)
    guard.set_busy(True)
    guard.http.open.assert_called_once()
    assert not guard.active
    guard.log.assert_called_once_with("protection_unavailable", error="TimeoutError", requested=True)


def test_protected_delay(worker, monkeypatch):
    guard = worker.protection = Mock(active=False)
    worker.sqs.receive_message.return_value = {"Messages": [message(record())]}
    worker.storage.s3.get_object.return_value = response(jpeg())
    assert worker.delay == 0
    worker.delay = 2
    pause = Mock()
    monkeypatch.setattr("worker.worker.time.sleep", pause)
    assert worker.run(Event(), once=True) == 0
    pause.assert_called_once_with(2)
    assert [c.args[0] for c in guard.set_busy.call_args_list] == [True, False]


def test_drain_after_failure(worker):
    worker.sqs.receive_message.side_effect = [{"Messages": [message()]}, {}]
    assert worker.run(Event(), drain=True) == 1
    assert worker.sqs.receive_message.call_count == 2
    worker.sqs.delete_message.assert_not_called()


def test_bounded_poll_errors(worker):
    stop = Mock()
    stop.is_set.return_value = False
    worker.sqs.receive_message.side_effect = denied()
    assert worker.run(stop) == 2
    assert worker.sqs.receive_message.call_count == 5
    assert [c.args[0] for c in stop.wait.call_args_list] == [1, 2, 4, 8]


def test_stop_after_active_message(worker):
    stop = Event()
    worker.sqs.receive_message.return_value = {"Messages": [message(record())]}
    worker.storage.s3.get_object.return_value = response(jpeg())
    worker.storage.s3.put_object.side_effect = lambda **_: stop.set()
    assert worker.run(stop) == 0
    worker.sqs.receive_message.assert_called_once()
    worker.sqs.delete_message.assert_called_once()


def test_shutdown_after_failed_input_is_graceful(worker):
    stop = Event()
    worker.sqs.receive_message.return_value = {"Messages": [message(record())]}

    def failed_job(receipt):
        stop.set()
        return False

    worker.handle = failed_job
    assert worker.run(stop) == 0
    worker.sqs.delete_message.assert_not_called()


def test_stop_during_poll_releases_new_receipt(worker):
    stop = Event()

    def ending_poll(**kwargs):
        stop.set()
        return {"Messages": [message(record())]}

    worker.sqs.receive_message.side_effect = ending_poll
    assert worker.run(stop) == 0
    worker.sqs.change_message_visibility.assert_called_once_with(
        QueueUrl=URL, ReceiptHandle="private-handle", VisibilityTimeout=0
    )
    worker.jobs.claim.assert_not_called()
    worker.sqs.delete_message.assert_not_called()


@pytest.mark.parametrize("failure", [None, "role", "static", "missing-endpoint"])
def test_ecs_role_guard(monkeypatch, caplog, failure):
    from worker import worker as module

    session = Mock()
    role = "other" if failure == "role" else "worker-task"
    session.client.return_value.get_caller_identity.return_value = {
        "Account": ACCOUNT,
        "Arn": f"arn:aws:sts::{ACCOUNT}:assumed-role/{role}/session",
    }
    session.client.return_value.get_queue_attributes.return_value = {
        "Attributes": {"VisibilityTimeout": "120"}
    }
    monkeypatch.setattr(module.boto3, "Session", lambda **kw: session)
    for name in (
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI",
    ):
        monkeypatch.delenv(name, raising=False)
    for name, value in dict(
        AWS_REGION="ap-south-1",
        QUEUE_URL=URL,
        DYNAMODB_TABLE="jobs",
        INPUT_BUCKET="source",
        OUTPUT_BUCKET="target",
        EXPECTED_TASK_ROLE="worker-task",
    ).items():
        monkeypatch.setenv(name, value)
    if failure != "missing-endpoint":
        monkeypatch.setenv("AWS_CONTAINER_CREDENTIALS_RELATIVE_URI", "/test-only")
    if failure == "static":
        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test-only")
    if failure:
        with pytest.raises(ValueError, match="ECS identity"):
            Worker.from_env()
    else:
        with caplog.at_level(logging.INFO, logger="pixelflow"):
            assert Worker.from_env().visibility == 120
        assert "task_role_verified" in caplog.text and "test-only" not in caplog.text


def test_wrong_account_and_same_bucket(monkeypatch):
    from worker import worker as module

    session = Mock()
    session.client.return_value.get_caller_identity.return_value = {"Account": "999999999999"}
    monkeypatch.setattr(module.boto3, "Session", lambda **kw: session)
    for name, value in dict(
        AWS_REGION="ap-south-1", QUEUE_URL=URL, INPUT_BUCKET="source", OUTPUT_BUCKET="target"
    ).items():
        monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match="caller account"):
        Worker.from_env()
    with pytest.raises(ValueError, match="distinct"):
        Storage(Mock(), "source", "source", ACCOUNT)
