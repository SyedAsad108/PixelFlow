"""Run the PixelFlow SQS consumer locally or as an ECS task."""

import argparse
import json
import logging
import os
import re
import signal
import sys
import time
from datetime import UTC, datetime
from threading import Event
from uuid import uuid4

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from .config import ImageConfig
from .database import JobStore, batch_id
from .errors import classify_failure
from .heartbeat import Heartbeat
from .health import Liveness
from .image_processor import ImageValidationError, process_image
from .protection import TaskProtection
from .queue_service import InvalidEvent, parse_uploads, receive
from .storage_service import Storage, image_id, thumbnail_key, variant_key

LOGGER = logging.getLogger("pixelflow")
WORKER_ID = uuid4().hex[:12]


def log(event: str, level: int = logging.INFO, /, **details) -> None:
    LOGGER.log(
        level,
        json.dumps(
            {
                "timestamp": datetime.now(UTC).isoformat(timespec="milliseconds"),
                "level": logging.getLevelName(level),
                "workerId": WORKER_ID,
                "event": event,
                **details,
            }
        ),
    )


def error_code(error: Exception) -> str:
    if isinstance(error, ImageValidationError):
        return error.code
    if isinstance(error, ClientError):
        return error.response["Error"]["Code"]
    return type(error).__name__


class Worker:
    def __init__(
        self,
        sqs,
        url: str,
        storage: Storage,
        config: ImageConfig,
        jobs: JobStore,
        visibility: int,
        prefix: str = "",
    ):
        self.sqs = sqs
        self.url = url
        self.storage = storage
        self.config = config
        self.prefix = prefix
        self.jobs = jobs
        self.visibility = visibility
        self.delay = float(os.getenv("DEMO_PROCESSING_DELAY", "0"))
        if not 0 <= self.delay <= 10:
            raise ValueError("Demo delay must be between 0 and 10 seconds")
        self.protection = TaskProtection(os.getenv("ECS_AGENT_URI"), log)
        self.liveness = Liveness()
        if not 3 <= jobs.lease_seconds < visibility:
            raise ValueError("Lease must be at least 3 seconds and shorter than visibility")

    @classmethod
    def from_env(cls, prefix: str = "") -> "Worker":
        region = os.environ["AWS_REGION"]
        source = os.environ["INPUT_BUCKET"]
        target = os.environ["OUTPUT_BUCKET"]
        url = os.environ["QUEUE_URL"]
        config = ImageConfig.from_env()
        session = boto3.Session(region_name=region)
        caller = session.client("sts").get_caller_identity()
        account = caller["Account"]
        expected_role = os.getenv("EXPECTED_TASK_ROLE")
        if expected_role:
            prefix_arn = f"arn:aws:sts::{account}:assumed-role/{expected_role}/"
            if (
                not caller["Arn"].startswith(prefix_arn)
                or "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI" not in os.environ
                or any(
                    name in os.environ
                    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN")
                )
            ):
                raise ValueError("Unexpected ECS identity")
            log("task_role_verified", role=expected_role, source="ecs-container")
        base = f"https://sqs.{region}.amazonaws.com/{account}/"
        if not url.startswith(base) or not re.fullmatch(r"[\w-]+", url[len(base) :]):
            raise ValueError("Queue URL must match the AWS region and caller account")
        storage = Storage(session.client("s3"), source, target, account)
        sqs = session.client("sqs")
        attrs = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["VisibilityTimeout"])
        visibility = int(attrs["Attributes"]["VisibilityTimeout"])
        jobs = JobStore(
            session.client("dynamodb"),
            os.environ["DYNAMODB_TABLE"],
            source,
            target,
            int(os.getenv("LEASE_SECONDS", str(min(60, visibility // 2)))),
        )
        return cls(sqs, url, storage, config, jobs, visibility, prefix)

    def handle(self, message: dict) -> bool:
        context = {
            "messageId": message["MessageId"],
            "attempt": int(message["Attributes"]["ApproximateReceiveCount"]),
        }
        try:
            uploads = parse_uploads(message["Body"], self.storage.source, self.prefix)
        except InvalidEvent as exc:
            log("invalid_event", logging.ERROR, **context, reason=str(exc))
            return False

        if not uploads:
            log("test_event", **context)
        else:
            success = True
            with Heartbeat(
                self.jobs, self.sqs, self.url, message["ReceiptHandle"], self.visibility
            ) as heartbeat:
                for upload in uploads:
                    if not self.process_record(upload, context, heartbeat):
                        success = False
            if heartbeat.error:
                log("renewal_failed", logging.ERROR, **context, error=error_code(heartbeat.error))
                return False
            if not success:
                return False
        try:
            self.sqs.delete_message(QueueUrl=self.url, ReceiptHandle=message["ReceiptHandle"])
        except (BotoCoreError, ClientError) as exc:
            log("ack_failed", logging.ERROR, **context, error=error_code(exc))
            return False
        log("acknowledged", **context, records=len(uploads))
        return True

    def process_record(self, upload, context, heartbeat: Heartbeat) -> bool:
        output = thumbnail_key(upload.key)
        context = dict(
            context, imageId=image_id(upload.key), batchId=batch_id(upload.key), thumbnailKey=output
        )
        start = time.monotonic()
        stage = "claim"
        claim = None
        reused_variants = 0
        try:
            heartbeat.check()
            claim = self.jobs.claim(upload, WORKER_ID, context["attempt"])
            if claim is None:
                log("duplicate_completed", **context)
                return True
            raw_corr = getattr(claim, "correlation_id", None)
            correlation_id = raw_corr if isinstance(raw_corr, str) and raw_corr else context["messageId"]
            context["correlationId"] = correlation_id
            if getattr(claim, "recovered_lease", False) is True:
                log("lease_recovered", **context)
            heartbeat.track(claim)
            stage = "download"
            data = self.storage.download(upload, self.config.max_image_bytes)
            stage = "process"
            if self.delay:
                time.sleep(self.delay)
            raw_transform = getattr(claim, "transform", None)
            custom_transform = raw_transform if isinstance(raw_transform, dict) else None
            result = process_image(data, self.config, transform=custom_transform)
            stage = "ownership"
            heartbeat.check()
            self.jobs.renew(claim)
            stage = "upload"
            metadata_to_save = dict(result.metadata)
            primary_key = output
            if custom_transform and result.variants:
                variants_meta = {}
                primary_variant = next(
                    (v for v in result.variants if v.format == "JPEG" and v.max_edge == 300),
                    result.variants[0],
                )
                for variant in result.variants:
                    v_key = variant_key(
                        upload.key, variant.variant_id, variant.extension, legacy_primary=False
                    )
                    reused = self.storage.upload_variant(v_key, variant.bytes_data, variant.content_type)
                    if reused:
                        reused_variants += 1
                        log("variant_reused", **context, variantId=variant.variant_id)
                    if variant.variant_id == primary_variant.variant_id:
                        primary_key = v_key
                    variants_meta[variant.variant_id] = {
                        "variantId": variant.variant_id,
                        "bucket": self.storage.target,
                        "key": v_key,
                        "format": variant.format,
                        "contentType": variant.content_type,
                        "maxEdge": variant.max_edge,
                        "width": variant.width,
                        "height": variant.height,
                        "size": len(variant.bytes_data),
                        "sha256": variant.sha256,
                    }
                metadata_to_save["variants"] = variants_meta
            else:
                self.storage.upload(output, result.thumbnail)
            context["thumbnailKey"] = primary_key
            stage = "completion"
            heartbeat.track(None)
            heartbeat.check()
            self.jobs.complete(claim, upload, metadata_to_save, thumbnail_key_override=primary_key)
        except Exception as exc:
            heartbeat.track(None)
            code = error_code(exc)
            failure_type = classify_failure(code)
            if stage == "claim" and code == "ConditionalCheckFailedException":
                log("lease_conflict", logging.WARNING, **context, error=code)
            if claim:
                try:
                    self.jobs.retry(claim, stage, code, failure_type=failure_type)
                except Exception as retry_error:
                    log("retry_update_failed", logging.ERROR, **context, error=error_code(retry_error))
            log(
                "record_failed",
                logging.ERROR,
                **context,
                stage=stage,
                error=code,
                failureType=failure_type,
            )
            return False
        summary = {
            "inputBytes": result.metadata.get("originalSize", 0),
            "outputBytes": result.metadata.get("thumbnailSize", 0),
            "savedBytes": max(
                0,
                int(result.metadata.get("originalSize", 0)) - int(result.metadata.get("thumbnailSize", 0)),
            ),
            **result.metadata,
        }
        log(
            "thumbnail_written",
            **context,
            variantCount=len(result.variants) or 1,
            reusedVariants=reused_variants,
            elapsedMs=round((time.monotonic() - start) * 1000),
            **summary,
        )
        return True

    def run(self, stop: Event, *, once: bool = False, drain: bool = False) -> int:
        log(
            "worker_started",
            demoDelaySeconds=self.delay,
            maxImageBytes=self.config.max_image_bytes,
            maxImagePixels=self.config.max_image_pixels,
        )
        try:
            return self._consume(stop, once=once, drain=drain)
        finally:
            self.protection.set_busy(False)

    def _consume(self, stop: Event, *, once: bool, drain: bool) -> int:
        failures = 0
        poll_errors = 0
        while not stop.is_set():
            self.liveness.tick()
            try:
                message = receive(
                    self.sqs, self.url, wait_seconds=5 if drain or self.protection.active else 20
                )
            except (BotoCoreError, ClientError) as exc:
                poll_errors += 1
                log("poll_failed", logging.ERROR, error=error_code(exc), run=poll_errors)
                if once or poll_errors >= 5:
                    return 2
                stop.wait(2 ** (poll_errors - 1))
                continue
            poll_errors = 0
            if message is not None and stop.is_set():
                # SIGTERM arrived during the long poll. Release new work immediately.
                try:
                    self.sqs.change_message_visibility(
                        QueueUrl=self.url, ReceiptHandle=message["ReceiptHandle"], VisibilityTimeout=0
                    )
                    log("released_on_shutdown", messageId=message["MessageId"])
                except (BotoCoreError, ClientError) as exc:
                    log("release_failed", logging.ERROR, error=error_code(exc))
                    failures += 1
                break
            if message is not None:
                self.protection.set_busy(True)
                if not self.handle(message):
                    failures += 1
            else:
                self.protection.set_busy(False)
                if drain:
                    break
            if once:
                break
        log("worker_stopped", failedMessages=failures)
        return 1 if failures and (once or drain) else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="Poll once for up to 20 seconds")
    mode.add_argument("--drain", action="store_true", help="Exit after one empty 5-second poll")
    parser.add_argument("--prefix", default="", help="Only process keys under this test prefix")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s", stream=sys.stdout)
    LOGGER.setLevel(logging.INFO)
    stop = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    try:
        worker = Worker.from_env(args.prefix)
        if os.environ.get("ENABLE_LIVENESS") == "true":
            worker.liveness.start()
    except (KeyError, ValueError, ClientError, BotoCoreError) as exc:
        log(
            "configuration_failed",
            logging.ERROR,
            error=error_code(exc),
            variable=exc.args[0] if isinstance(exc, KeyError) else None,
        )
        return 2
    return worker.run(stop, once=args.once, drain=args.drain)


if __name__ == "__main__":
    raise SystemExit(main())
