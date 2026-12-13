"""Local S3 notification and isolated smoke-test behavior. No AWS credentials needed."""

import json
from unittest.mock import Mock
from urllib.parse import quote_plus

import pytest

from tests.integration import s3_sqs_events


def body(*keys, bucket="source"):
    return json.dumps(
        {
            "Records": [
                {
                    "eventSource": "aws:s3",
                    "eventName": "ObjectCreated:Put",
                    "s3": {"bucket": {"name": bucket}, "object": {"key": quote_plus(key)}},
                }
                for key in keys
            ]
        }
    )


def message(key, attempt=1):
    return {
        "Messages": [
            {
                "MessageId": key,
                "Body": body(key),
                "ReceiptHandle": f"handle-{attempt}",
                "Attributes": {"ApproximateReceiveCount": str(attempt)},
            }
        ]
    }


@pytest.fixture
def checks():
    cfg = dict(input_bucket="source", output_bucket="out", queue_url="jobs", dlq_url="dlq")
    live = s3_sqs_events.LiveChecks(Mock(), cfg, "123456789012")
    live.prefix = "run"
    live.limit = 3
    live.visibility = 120
    return live


def test_decode_and_multiple_records():
    expected = {"run/one + two.jpg", "run/three.jpg"}
    assert s3_sqs_events.event_keys(body(*expected), "source", expected) == expected


@pytest.mark.parametrize(
    "foreign",
    [
        body("run/a.jpg", bucket="another"),
        body("run/a.jpg", "another/key"),
        "{}",
        json.dumps({"Event": "s3:TestEvent", "Bucket": "another"}),
    ],
)
def test_never_delete_unknown_messages(checks, foreign):
    checks.owned.add("run/a.jpg")
    checks.sqs.receive_message.return_value = {"Messages": [{"Body": foreign}]}
    with pytest.raises(RuntimeError):
        checks.receive("jobs")
    checks.cleanup()
    checks.sqs.delete_message.assert_not_called()


def test_input_probe(checks):
    probe = json.dumps({"Event": "s3:TestEvent", "Bucket": "source"})
    checks.sqs.receive_message.return_value = {
        "Messages": [{"Body": probe, "ReceiptHandle": "probe", "MessageId": "1"}]
    }
    assert checks.receive("jobs") is None
    checks.sqs.delete_message.assert_called_once_with(QueueUrl="jobs", ReceiptHandle="probe")


def test_visibility_uses_latest_handle(checks, monkeypatch):
    key = "run/visibility.jpg"
    checks.sqs.receive_message.side_effect = [message(key), {}, message(key, 2)]
    clock = iter([0, 0, 0, 1, 2, 120])
    monkeypatch.setattr(s3_sqs_events, "time", Mock(monotonic=lambda: next(clock)))
    checks.visibility_test()
    checks.sqs.delete_message.assert_called_once_with(QueueUrl="jobs", ReceiptHandle="handle-2")
    assert not checks.receipts


def test_redrive_only_acknowledges_dlq(checks):
    key = "run/redrive.jpg"
    checks.sqs.receive_message.side_effect = [
        message(key),
        message(key, 2),
        message(key, 3),
        {},
        message(key, 4),
    ]
    checks.redrive_test()
    assert checks.sqs.change_message_visibility.call_count == 3
    checks.sqs.delete_message.assert_called_once_with(QueueUrl="dlq", ReceiptHandle="handle-4")
    assert not checks.receipts


def test_cleanup_when_delivery_check_fails(checks):
    checks.sqs.receive_message.side_effect = [{}, message("other/run.jpg")]
    with pytest.raises(RuntimeError, match="Unrelated event"):
        checks.run()
    checks.s3.delete_object.assert_called_once_with(
        Bucket="source", Key="run/single + space.jpg", ExpectedBucketOwner="123456789012"
    )
    checks.sqs.delete_message.assert_not_called()
