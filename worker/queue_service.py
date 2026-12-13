"""Parse direct S3 notifications. A single SQS receipt can cover multiple records."""

import json
import re
from dataclasses import dataclass
from urllib.parse import unquote_plus


class InvalidEvent(ValueError):
    """An untrusted or malformed notification that must not be acknowledged."""


@dataclass(frozen=True)
class Upload:
    key: str
    etag: str | None = None
    uploaded_at: str | None = None
    size: int | None = None


def parse_uploads(body: str, source: str, prefix: str = "") -> list[Upload]:
    try:
        event = json.loads(body)
    except (ValueError, RecursionError) as exc:
        raise InvalidEvent("Invalid JSON") from exc
    if not isinstance(event, dict):
        raise InvalidEvent("Expected an S3 notification")
    if event.get("Event") == "s3:TestEvent":
        if event.get("Bucket") != source or "Records" in event:
            raise InvalidEvent("Unexpected S3 test event")
        return []

    records = event.get("Records")
    if not isinstance(records, list) or not records:
        raise InvalidEvent("Missing S3 records")

    uploads = []
    for record in records:
        try:
            if (
                record["eventSource"] != "aws:s3"
                or not record["eventName"].startswith("ObjectCreated:")
                or record["s3"]["bucket"]["name"] != source
            ):
                raise InvalidEvent("Unexpected source or operation")
            obj = record["s3"]["object"]
            encoded = obj["key"]
            if not isinstance(encoded, str) or re.search(r"%(?![0-9a-fA-F]{2})", encoded):
                raise InvalidEvent("Invalid key encoding")
            key = unquote_plus(encoded, errors="strict")
            if not 1 <= len(key.encode("utf-8")) <= 1024 or not key.startswith(prefix):
                raise InvalidEvent("Unexpected key")
            etag = obj.get("eTag")
            if etag is not None and (
                not isinstance(etag, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", etag)
            ):
                raise InvalidEvent("Invalid object tag")
        except (KeyError, TypeError, AttributeError, UnicodeError) as exc:
            raise InvalidEvent("Malformed S3 record") from exc
        event_time, size = record.get("eventTime"), obj.get("size")
        if event_time is not None and not isinstance(event_time, str):
            raise InvalidEvent("Invalid event time")
        if size is not None and (type(size) is not int or size < 0):
            raise InvalidEvent("Invalid object size")
        uploads.append(Upload(key, etag, event_time, size))
    return uploads


def receive(sqs, url: str, wait_seconds: int = 20) -> dict | None:
    response = sqs.receive_message(
        QueueUrl=url,
        MaxNumberOfMessages=1,
        WaitTimeSeconds=wait_seconds,
        MessageSystemAttributeNames=["ApproximateReceiveCount"],
    )
    messages = response.get("Messages", [])
    return messages[0] if messages else None
