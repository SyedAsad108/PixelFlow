import hashlib
import json
import os
import secrets
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import boto3
import pytest
import yaml  # type: ignore[import-untyped]
from jsonschema import Draft202012Validator, FormatChecker
from botocore.config import Config
from moto import mock_aws

from backend.api import ROUTES, Api
from backend.contracts import Cursors
from backend.jobs import Jobs
from backend.monitoring import Monitoring
from backend.signing import Transfers
from worker.database import JobStore

ISSUER = "https://identity.example.invalid"
AUDIENCE = "local-client"
SOURCE, OUTPUT = "local-originals", "local-thumbnails"
TABLE = "local-jobs"
REGION = "ap-south-1"
SINGLE = "POST /images/upload-url"
BATCH = "POST /uploads/batch"
DETAIL = "GET /images/{imageId}"
THUMB = DETAIL + "/thumbnail"
PROGRESS = "GET /batches/{batchId}"


def file(data=b"abc", name="photo.jpg", mime="image/jpeg"):
    return {
        "filename": name,
        "size": len(data),
        "contentType": mime,
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def event(route, body=None, user="alice", key="client-request-001", path=None, query=None):
    return {
        "version": "2.0",
        "routeKey": route,
        "pathParameters": path,
        "queryStringParameters": query,
        "requestContext": {
            "authorizer": {
                "jwt": {
                    "claims": {"sub": user, "iss": ISSUER, "aud": AUDIENCE, "exp": "4102444800"},
                    "scopes": ["pixelflow/images"],
                }
            }
        },
        "headers": {"idempotency-key": key, "content-type": "application/json"},
        "body": None if body is None else json.dumps(body),
    }


@pytest.fixture(scope="session")
def contract():
    path = Path(__file__).resolve().parents[2] / "backend" / "openapi.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@pytest.fixture
def app(monkeypatch, contract):
    # No account profile, metadata lookup or real network fallback, even on a test mistake.
    for key in ("AWS_PROFILE", "AWS_DEFAULT_PROFILE", "AWS_ENDPOINT_URL"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    monkeypatch.setenv("AWS_CONFIG_FILE", os.devnull)
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", os.devnull)

    def deny_network(*args, **kwargs):
        pytest.fail("Unexpected AWS network call")

    monkeypatch.setattr("botocore.httpsession.URLLib3Session.send", deny_network)
    with mock_aws():
        session = boto3.Session(region_name=REGION)
        db = session.client("dynamodb")
        db.create_table(
            TableName=TABLE,
            BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "imageId", "KeyType": "HASH"}],
            AttributeDefinitions=[
                {"AttributeName": k, "AttributeType": "S"}
                for k in ("imageId", "batchId", "ownerId", "createdOrder")
            ],
            GlobalSecondaryIndexes=[
                {
                    "IndexName": "batchId-index",
                    "Projection": {"ProjectionType": "ALL"},
                    "KeySchema": [{"AttributeName": "batchId", "KeyType": "HASH"}],
                },
                {
                    "IndexName": "owner-created-index",
                    "Projection": {"ProjectionType": "ALL"},
                    "KeySchema": [
                        {"AttributeName": "ownerId", "KeyType": "HASH"},
                        {"AttributeName": "createdOrder", "KeyType": "RANGE"},
                    ],
                },
            ],
        )
        s3 = session.client("s3", config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}))
        for bucket in (SOURCE, OUTPUT):
            s3.create_bucket(Bucket=bucket, CreateBucketConfiguration={"LocationConstraint": REGION})
        jobs = Jobs(db, TABLE, SOURCE, Cursors(secrets.token_bytes(32)), 100)
        transfers = Transfers(s3, SOURCE, OUTPUT)
        monitoring = Monitoring(
            Mock(),
            Mock(),
            Mock(),
            "https://example.invalid/jobs",
            "https://example.invalid/dlq",
            "cluster",
            "service",
            "dev",
        )
        monitoring.ecs.describe_services.return_value = {
            "services": [{"desiredCount": 1, "runningCount": 1, "pendingCount": 0}]
        }
        now = SimpleNamespace(value=datetime(2026, 12, 13, 6, 0, tzinfo=UTC).timestamp())
        monkeypatch.setattr(
            "botocore.auth.get_current_datetime",
            lambda: datetime.fromtimestamp(now.value, UTC).replace(tzinfo=None),
        )
        api = Api(jobs, transfers, monitoring, ISSUER, AUDIENCE, True, lambda: now.value)
        original = Api.handle

        def checked(instance, request):
            result = original(instance, request)
            route = request.get("routeKey")
            if route in ROUTES:
                method, path = route.split()
                operation = contract["paths"][path][method.lower()]
                schema = operation["responses"].get(str(result["statusCode"]))
                if not schema:
                    assert result["statusCode"] >= 400
                    schema = contract["components"]["responses"]["Error"]
                body = schema["content"]["application/json"]["schema"]
                validator = Draft202012Validator(
                    {"components": contract["components"], **body}, format_checker=FormatChecker()
                )
                # Avoid printing signed URLs or secret headers on validation failure.
                problems = [
                    (list(e.path), e.validator) for e in validator.iter_errors(json.loads(result["body"]))
                ]
                assert not problems, (route, problems)
            return result

        monkeypatch.setattr(Api, "handle", checked)

        def call(route, *args, expected=200, **kwargs):
            response = api.handle(event(route, *args, **kwargs))
            assert response["statusCode"] == expected, (response["statusCode"], route)
            assert "no-store" in response["headers"]["cache-control"]
            return json.loads(response["body"])

        yield SimpleNamespace(
            api=api,
            call=call,
            jobs=jobs,
            monitor=monitoring,
            now=now,
            s3=s3,
            db=db,
            session=session,
            store=JobStore(db, TABLE, SOURCE, OUTPUT, 60),
        )
