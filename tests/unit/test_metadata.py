from unittest.mock import Mock

import boto3
import pytest
from botocore.exceptions import ClientError
from moto import mock_aws

from tests.unit.test_worker import ACCOUNT, URL, jpeg, message, record, response
from worker.config import ImageConfig
from worker.database import JobStore, batch_id, encode
from worker.heartbeat import Heartbeat
from worker.queue_service import Upload
from worker.reconcile import observe, reconcile_message
from worker.storage_service import Storage, image_id, thumbnail_key
from worker.worker import Worker


@pytest.fixture
def jobs(monkeypatch):
    # Moto receives the DynamoDB expressions. No real AWS endpoints or profile.
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    with mock_aws():
        db = boto3.client("dynamodb", region_name="ap-south-1")
        db.create_table(
            TableName="test-jobs",
            BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "imageId", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": k, "AttributeType": "S"} for k in ("imageId", "batchId")],
            GlobalSecondaryIndexes=[
                {
                    "IndexName": "batchId-index",
                    "Projection": {"ProjectionType": "ALL"},
                    "KeySchema": [{"AttributeName": "batchId", "KeyType": "HASH"}],
                }
            ],
        )
        yield JobStore(db, "test-jobs", "source", "target", 60)


@pytest.fixture
def consumer(jobs):
    return Worker(Mock(), URL, Storage(Mock(), "source", "target", ACCOUNT), ImageConfig(), jobs, 120)


KEY = "uploads/test-batch/one.jpg"
UPLOAD = Upload(KEY, "abc123", "2026-12-12T19:10:00Z", 1234)
ID = image_id(KEY)


def expire(jobs):
    jobs.client.update_item(
        TableName=jobs.table,
        Key=encode({"imageId": ID}),
        UpdateExpression="SET leaseUntil = :old",
        ExpressionAttributeValues=encode({":old": 1}),
    )


def test_register_and_batch(jobs):
    assert jobs.register(UPLOAD) == ID
    initial = jobs.get(ID)
    assert initial["status"] == "PENDING" and initial["attempts"] == 0
    assert initial["originalSize"] == 1234 and initial["uploadedAt"] == UPLOAD.uploaded_at
    assert initial["filename"] == "one.jpg" and initial["batchId"] == "test-batch"
    other = jobs.register(Upload("uploads/test-batch/two.png"))
    jobs.register(Upload("standalone.png"))
    assert {j["imageId"] for j in jobs.batch("test-batch")} == {ID, other}
    assert batch_id("standalone.png") == "single-" + image_id("standalone.png")
    assert thumbnail_key(KEY) == f"thumbnails/{ID}.jpg"


def test_claim_race_expiry_and_fencing(jobs):
    old = jobs.claim(UPLOAD, "worker-1", 1)
    conflict = jobs.client.exceptions.ConditionalCheckFailedException
    with pytest.raises(conflict):
        jobs.claim(UPLOAD, "worker-2", 1)
    assert jobs.reconcile(UPLOAD, "unrelated-duplicate") == "PROCESSING"
    expire(jobs)
    with pytest.raises(conflict):
        jobs.complete(old, UPLOAD, {})
    new = jobs.claim(UPLOAD, "worker-2", 2)
    assert old.token != new.token
    for stale_action in [
        lambda: jobs.renew(old),
        lambda: jobs.retry(old, "download", "error"),
        lambda: jobs.complete(old, UPLOAD, {}),
    ]:
        with pytest.raises(conflict):
            stale_action()
    jobs.complete(new, UPLOAD, {"thumbnailSize": 42})
    item = jobs.get(ID)
    assert item["workerId"] == "worker-2" and item["attempts"] == 2
    assert item["sqsReceiveCount"] == 2 and item["thumbnailSize"] == 42
    assert not {"claimToken", "leaseUntil"} & item.keys()
    assert jobs.reconcile(UPLOAD, "duplicate") == "COMPLETED"
    assert jobs.claim(UPLOAD, "worker-3", 3) is None
    assert jobs.get(ID) == item


def test_claim_rejects_changed_source(jobs):
    jobs.register(UPLOAD)
    with pytest.raises(ValueError):
        jobs.claim(Upload(KEY, "new-etag"), "worker-1", 1)
    assert jobs.get(ID)["status"] == "PENDING"


def test_complete_then_replay(consumer):
    s3 = consumer.storage.s3
    s3.get_object.return_value = response(jpeg())
    event = message(record(KEY))
    assert consumer.handle(event)
    before = consumer.jobs.get(ID)
    assert before["status"] == "COMPLETED" and before["originalWidth"] == 600
    assert before["thumbnailHeight"] == 200 and before["thumbnailWidth"] == 300
    assert before["originalSize"] == len(jpeg()) and before["processingTimeMs"] >= 0
    assert before["thumbnailSize"] == len(s3.put_object.call_args.kwargs["Body"])
    assert consumer.handle(event)
    assert consumer.jobs.get(ID) == before
    assert consumer.sqs.delete_message.call_count == 2
    assert s3.get_object.call_count == s3.put_object.call_count == 1


def test_dlq_reconciliation_mixed_message(consumer):
    other = "uploads/test-batch/bad.jpg"
    event = message(record(KEY), record(other))
    consumer.storage.s3.get_object.side_effect = [response(jpeg()), response(b"bad"), response(b"bad")]
    for expected in (1, 2):
        assert not consumer.handle(event)
        item = consumer.jobs.get(image_id(other))
        assert item["status"] == "RETRYING" and item["attempts"] == expected
        assert item["errorCode"] == "INVALID_IMAGE"
    assert consumer.jobs.get(ID)["attempts"] == 1
    results = reconcile_message(consumer, event)
    assert results == {ID: "COMPLETED", image_id(other): "FAILED"}
    terminal = consumer.jobs.get(image_id(other))
    assert terminal["dlqMessageId"] == "message-id" and terminal["failedAt"]
    assert reconcile_message(consumer, event) == results
    assert consumer.jobs.get(image_id(other)) == terminal
    consumer.sqs.delete_message.assert_not_called()


def test_retry_can_recover(consumer):
    consumer.storage.s3.get_object.side_effect = [OSError(), response(jpeg())]
    event = message(record(KEY))
    assert not consumer.handle(event)
    assert consumer.jobs.get(ID)["status"] == "RETRYING"
    assert consumer.handle(event)
    item = consumer.jobs.get(ID)
    assert item["status"] == "COMPLETED" and item["attempts"] == 2
    assert "errorCode" not in item and "errorStage" not in item


def test_no_ack_if_busy_or_database_down(consumer):
    consumer.jobs.claim(UPLOAD, "other", 1)
    assert not consumer.handle(message(record(KEY)))
    consumer.jobs.client.put_item = Mock(side_effect=OSError())
    assert not consumer.handle(message(record(KEY)))
    consumer.storage.s3.get_object.assert_not_called()
    consumer.sqs.delete_message.assert_not_called()


def test_heartbeat_renews_both(consumer, monkeypatch):
    from worker import database

    clock = Mock(return_value=1000)
    monkeypatch.setattr(database, "time", Mock(time=clock))
    claim = consumer.jobs.claim(UPLOAD, "one", 1)
    heartbeat = Heartbeat(consumer.jobs, consumer.sqs, URL, "receipt", 120)
    heartbeat.track(claim)
    clock.return_value = 1020
    heartbeat.beat()
    assert consumer.jobs.get(ID)["leaseUntil"] == 1080
    consumer.sqs.change_message_visibility.assert_called_once_with(
        QueueUrl=URL, ReceiptHandle="receipt", VisibilityTimeout=120
    )


def test_reconciler_retains_message(consumer):
    consumer.sqs.get_queue_attributes.return_value = {
        "Attributes": {"RedrivePolicy": '{"deadLetterTargetArn":"arn:aws:sqs:ap-south-1:123456789012:dlq"}'}
    }
    consumer.sqs.receive_message.return_value = {"Messages": [message(record(KEY))]}
    with pytest.raises(ValueError):
        observe(consumer, URL)
    assert observe(consumer, URL.replace("/jobs", "/dlq")) == {ID: "FAILED"}
    assert consumer.jobs.get(ID)["errorCode"] == "RECEIVE_LIMIT"
    consumer.sqs.delete_message.assert_not_called()


def test_live_verifier_skips_retained_failure_from_another_batch(consumer):
    from tests.integration.dlq_lease_recovery import MetadataChecks

    verifier = MetadataChecks.__new__(MetadataChecks)
    verifier.worker = consumer
    verifier.dlq = URL.replace("/jobs", "/dlq")
    consumer.prefix = "uploads/test-batch/"
    consumer.sqs.get_queue_attributes.return_value = {
        "Attributes": {"RedrivePolicy": '{"deadLetterTargetArn":"arn:aws:sqs:ap-south-1:123456789012:dlq"}'}
    }
    previous = "uploads/other-run/bad.jpg"
    consumer.sqs.receive_message.side_effect = [
        {"Messages": [message(record(previous))]},
        {"Messages": [message(record(KEY))]},
    ]
    assert verifier.observe_fixture() == {ID: "FAILED"}
    assert consumer.jobs.get(image_id(previous)) == {}
    consumer.sqs.delete_message.assert_not_called()


def test_commit_failure_keeps_receipt_for_retry(consumer):
    consumer.storage.s3.get_object.return_value = response(jpeg())
    consumer.jobs.complete = Mock(side_effect=OSError())
    assert not consumer.handle(message(record(KEY)))
    assert consumer.jobs.get(ID)["status"] == "RETRYING"
    assert consumer.jobs.get(ID)["errorStage"] == "completion"
    consumer.sqs.delete_message.assert_not_called()


@pytest.mark.parametrize("match", [True, False])
def test_crash_after_put(consumer, match):
    s3 = consumer.storage.s3
    data = jpeg()
    s3.get_object.return_value = response(data)
    s3.put_object.side_effect = ClientError({"Error": {"Code": "PreconditionFailed"}}, "PutObject")

    def existing(**kwargs):
        put = s3.put_object.call_args.kwargs
        assert put["IfNoneMatch"] == "*"
        return {
            "ContentType": "image/jpeg",
            "ChecksumSHA256": put["ChecksumSHA256"] if match else "different",
        }

    s3.head_object.side_effect = existing
    assert consumer.handle(message(record(KEY))) == match
    assert consumer.jobs.get(ID)["status"] == ("COMPLETED" if match else "RETRYING")
    assert consumer.sqs.delete_message.called == match
