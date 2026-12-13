"""Observe the project DLQ, reconcile job state and leave messages for inspection."""

import argparse
import json
import logging
import os
import sys

from botocore.exceptions import BotoCoreError, ClientError

from .queue_service import InvalidEvent, parse_uploads
from .storage_service import image_id
from .worker import LOGGER, Worker, error_code, log


def reconcile_message(worker: Worker, message: dict) -> dict[str, str]:
    uploads = parse_uploads(message["Body"], worker.storage.source, worker.prefix)
    results = {}
    for upload in uploads:
        status = worker.jobs.reconcile(upload, message["MessageId"])
        identity = image_id(upload.key)
        results[identity] = status
        log("dlq_observed", imageId=identity, status=status, messageId=message["MessageId"])
    return results


def observe(worker: Worker, url: str, wait: int = 5, hide: int = 300) -> dict[str, str] | None:
    # Never consume the main queue accidentally or follow a cross-account URL.
    if url == worker.url or not url.startswith(worker.url.rsplit("/", 1)[0] + "/"):
        raise ValueError("Use the corresponding dead-letter queue")
    attrs = worker.sqs.get_queue_attributes(QueueUrl=worker.url, AttributeNames=["RedrivePolicy"])
    target = json.loads(attrs["Attributes"]["RedrivePolicy"])["deadLetterTargetArn"]
    if url != worker.url.rsplit("/", 1)[0] + "/" + target.rsplit(":", 1)[-1]:
        raise ValueError("DLQ does not match the redrive policy")
    response = worker.sqs.receive_message(QueueUrl=url, WaitTimeSeconds=wait,
                                          MaxNumberOfMessages=1, VisibilityTimeout=hide)
    messages = response.get("Messages", [])
    if not messages:
        return None
    return reconcile_message(worker, messages[0])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watch", action="store_true", help="Continue polling until interrupted")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s", stream=sys.stdout)
    LOGGER.setLevel(logging.INFO)
    try:
        worker = Worker.from_env()
        url = os.environ["DLQ_URL"]
        while True:
            try:
                result = observe(worker, url, wait=20 if args.watch else 5)
            except InvalidEvent as exc:
                log("dlq_invalid", logging.ERROR, error=error_code(exc))
                if args.watch:
                    continue
                return 1
            if result is None and not args.watch:
                return 0
    except KeyboardInterrupt:
        return 0
    except (KeyError, ClientError, BotoCoreError, ValueError) as exc:
        log("dlq_error", logging.ERROR, error=error_code(exc))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
