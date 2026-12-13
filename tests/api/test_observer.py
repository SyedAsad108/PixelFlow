import json
from unittest.mock import Mock

from backend.observer import observe
from worker.queue_service import Upload

from .conftest import SINGLE, SOURCE, file


def test_demo_observer(app):
    ticket = app.call(SINGLE, file(), expected=201)
    item = app.jobs.get(ticket["imageId"])
    upload = Upload(item["originalKey"], "abc")
    claim = app.store.claim(upload, "busy", 3)
    event = {
        "Records": [
            {
                "eventSource": "aws:s3",
                "eventName": "ObjectCreated:Put",
                "s3": {"bucket": {"name": SOURCE}, "object": {"key": upload.key, "eTag": upload.etag}},
            }
        ]
    }
    queue = Mock()
    queue.receive_message.return_value = {
        "Messages": [{"Body": "bad"}, {"Body": json.dumps(event), "MessageId": "test"}]
    }
    assert observe(app.store, queue, "fixture") == {"failed": 0, "skipped": 2}
    app.store.retry(claim, "process", "INVALID_IMAGE")
    assert observe(app.store, queue, "fixture") == {"failed": 1, "skipped": 1}
    assert observe(app.store, queue, "fixture") == {"failed": 0, "skipped": 2}
    assert app.jobs.get(ticket["imageId"])["status"] == "FAILED"
    queue.delete_message.assert_not_called()
