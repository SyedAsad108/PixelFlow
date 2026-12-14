"""HTTP API v2 Lambda adapter. Trust only the configured Gateway JWT authorizer."""

import json
import logging
import os
import time
from decimal import Decimal
from functools import lru_cache

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from .contracts import (
    BATCH,
    IMAGE,
    VARIANT,
    Cursors,
    Problem,
    actor,
    parse_body,
    public_job,
    require,
    validate_confirm,
    validate_files,
    validate_transform,
)
from .jobs import Jobs
from .monitoring import Monitoring
from .signing import Transfers

SINGLE = {"POST /images/upload-url", "POST /uploads"}
UPLOADS = SINGLE | {"POST /uploads/batch"}
LISTS = {"GET /images", "GET /failures"}
DETAIL = {
    "GET /images/{imageId}",
    "GET /images/{imageId}/thumbnail",
    "GET /images/{imageId}/variants/{variantId}",
}
ROUTES = (
    UPLOADS
    | LISTS
    | DETAIL
    | {
        "GET /health",
        "GET /metrics",
        "GET /batches/{batchId}",
        "POST /batches/{batchId}",
        "POST /failures/{imageId}/retry",
    }
)
LOG = logging.getLogger("pixelflow.api")


def number(value):
    if isinstance(value, Decimal) and value == int(value):
        return int(value)
    raise TypeError("Unexpected response value")


def response(status, body, retry_after=None):
    headers = {
        "content-type": "application/json",
        "cache-control": "private, no-store",
        "x-content-type-options": "nosniff",
        "referrer-policy": "no-referrer",
    }
    if retry_after is not None or status == 503:
        headers["retry-after"] = str(retry_after or 60)
    return {
        "statusCode": status,
        "headers": headers,
        "body": json.dumps(body, default=number, allow_nan=False),
    }


class Api:
    def __init__(
        self,
        jobs,
        transfers,
        monitoring,
        issuer,
        audience,
        admission=False,
        clock=time.time,
        sqs=None,
        queue_url="",
    ):
        if not issuer or not audience:
            raise ValueError("Authorizer settings required")
        self.jobs, self.transfers, self.monitoring = jobs, transfers, monitoring
        self.issuer, self.audience, self.admission, self.clock = issuer, audience, admission, clock
        self.sqs, self.queue_url = sqs, queue_url

    def ready(self):
        if not self.admission:
            return "suspended"
        tasks = self.monitoring.capacity()
        if not tasks["desired"]:
            return "suspended"
        return "open" if tasks["running"] else "unavailable"

    def dispatch(self, event):
        now = self.clock()
        route = event.get("routeKey")
        require(event.get("version") == "2.0" and route in ROUTES, 404, "NOT_FOUND")
        scope = "pixelflow/metrics" if route == "GET /metrics" else "pixelflow/images"
        owner = actor(event, self.issuer, self.audience, now, scope)
        if route in {"GET /metrics", "POST /failures/{imageId}/retry"} and os.getenv("OPERATOR_GROUP"):
            groups = event["requestContext"]["authorizer"]["jwt"]["claims"].get("cognito:groups", [])
            if isinstance(groups, str):
                groups = [g.strip() for g in groups.strip("[]").split(",")]
            require(isinstance(groups, list) and os.environ["OPERATOR_GROUP"] in groups, 403, "FORBIDDEN")
        params = event.get("queryStringParameters") or {}
        require(
            isinstance(params, dict)
            and (not params or route in LISTS or route == "GET /images/{imageId}/thumbnail")
        )
        if route in UPLOADS:
            request_id, data = parse_body(event)
            batch = route == "POST /uploads/batch"
            files = validate_files(data, batch)
            transform = validate_transform(data)
            require(self.ready() == "open", 503, "UPLOADS_PAUSED")
            rows, created = self.jobs.reserve(
                owner, request_id, files, data.get("batchId"), now, transform=transform
            )
            signed = [self.transfers.upload(row, self.clock()) for row in rows]
            payload = {"batchId": rows[0]["batchId"], "items": signed} if batch else signed[0]
            return response(201 if created else 200, payload)
        if route == "POST /batches/{batchId}":
            _, data = parse_body(event, require_key=False)
            uploaded_ids, failed_ids = validate_confirm(data)
            group = (event.get("pathParameters") or {}).get("batchId")
            require(isinstance(group, str) and BATCH.fullmatch(group), 404, "NOT_FOUND")
            return response(200, self.jobs.confirm(owner, group, uploaded_ids, failed_ids, now))
        if route == "POST /failures/{imageId}/retry":
            if event.get("body"):
                parse_body(event, require_key=False)
            identity = (event.get("pathParameters") or {}).get("imageId")
            require(isinstance(identity, str) and IMAGE.fullmatch(identity), 404, "NOT_FOUND")
            return response(202, self.jobs.manual_retry(owner, identity, self.sqs, self.queue_url, now))
        require(not event.get("body"))
        if route in LISTS:
            return response(200, self.jobs.gallery(owner, route.split()[1], params, now))
        if route == "GET /health":
            return response(200, {"status": "ok", "admission": self.ready()})
        if route == "GET /metrics":
            return response(200, self.monitoring.snapshot(now))
        path = event.get("pathParameters") or {}
        if route in DETAIL:
            identity = path.get("imageId")
            require(isinstance(identity, str) and IMAGE.fullmatch(identity), 404, "NOT_FOUND")
            job = self.jobs.owned(owner, identity)
            if route.endswith("/thumbnail"):
                require(set(params) <= {"variant"})
                variant_id = params.get("variant")
                if variant_id is not None:
                    require(
                        isinstance(variant_id, str) and bool(VARIANT.fullmatch(variant_id)),
                        400,
                        "INVALID_VARIANT",
                    )
                return response(200, self.transfers.download(job, now, variant_id=variant_id))
            if route == "GET /images/{imageId}/variants/{variantId}":
                variant_id = path.get("variantId")
                require(isinstance(variant_id, str) and bool(VARIANT.fullmatch(variant_id)), 404, "NOT_FOUND")
                return response(200, self.transfers.download(job, now, variant_id=variant_id))
            return response(200, public_job(job, now))
        group = path.get("batchId")
        require(isinstance(group, str) and BATCH.fullmatch(group), 404, "NOT_FOUND")
        return response(200, self.jobs.progress(owner, group))

    def handle(self, event):
        try:
            return self.dispatch(event)
        except Problem as exc:
            delay = 86400 - int(self.clock()) % 86400 if exc.status == 429 else None
            return response(exc.status, {"code": exc.code}, delay)
        except (BotoCoreError, ClientError) as exc:
            # Do not log URLs, input, credentials, SDK messages or object names.
            LOG.warning("dependency_error type=%s", type(exc).__name__)
            return response(503, {"code": "DEPENDENCY_UNAVAILABLE"})
        except Exception as exc:
            LOG.error("request_error type=%s", type(exc).__name__)
            return response(500, {"code": "INTERNAL_ERROR"})


@lru_cache(maxsize=1)
def configured():
    env = os.environ
    session = boto3.Session(region_name=env["AWS_REGION"])
    config = Config(connect_timeout=2, read_timeout=4, retries={"total_max_attempts": 2})

    def client(name):
        return session.client(name, config=config)

    secret = client("ssm").get_parameter(Name=env["CURSOR_PARAMETER"], WithDecryption=True)
    require(secret["Parameter"]["Type"] == "SecureString", 503, "INVALID_CONFIGURATION")
    cursors = Cursors(secret["Parameter"]["Value"].encode())
    jobs = Jobs(
        client("dynamodb"),
        env["DYNAMODB_TABLE"],
        env["INPUT_BUCKET"],
        cursors,
        int(env.get("DAILY_UPLOAD_LIMIT", "100")),
    )
    s3 = session.client(
        "s3", config=config.merge(Config(signature_version="s3v4", s3={"addressing_style": "virtual"}))
    )
    transfers = Transfers(s3, env["INPUT_BUCKET"], env["OUTPUT_BUCKET"])
    sqs = client("sqs")
    monitor = Monitoring(
        sqs,
        client("ecs"),
        client("cloudwatch"),
        env["QUEUE_URL"],
        env["DLQ_URL"],
        env["ECS_CLUSTER"],
        env["ECS_SERVICE"],
        env["ENVIRONMENT"],
        client("application-autoscaling"),
        alarm_prefix=f"pixelflow-{env['ENVIRONMENT']}-",
    )
    return Api(
        jobs,
        transfers,
        monitor,
        env["JWT_ISSUER"],
        env["JWT_AUDIENCE"],
        admission=env.get("ALLOW_UPLOADS") == "true",
        sqs=sqs,
        queue_url=env["QUEUE_URL"],
    )


def handler(event, context):
    try:
        api = configured()
    except Exception as exc:
        LOG.error("initialization_error type=%s", type(exc).__name__)
        return response(503, {"code": "SERVICE_UNAVAILABLE"})
    return api.handle(event)
