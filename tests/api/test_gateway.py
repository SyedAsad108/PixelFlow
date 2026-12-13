import json
import secrets
from datetime import UTC, datetime
from unittest.mock import Mock

import pytest
from botocore.stub import Stubber

from backend import api
from .conftest import AUDIENCE, ISSUER, OUTPUT, REGION, SINGLE, SOURCE, TABLE, event, file


def test_auth_required_on_every_route(app):
    for route in api.ROUTES:
        req = event(route)
        req["requestContext"] = {}
        req["headers"]["authorization"] = "Bearer unverified"
        assert app.api.handle(req)["statusCode"] == 401
    app.monitor.ecs.describe_services.assert_not_called()


@pytest.mark.parametrize(
    "claim,value", [("iss", "other"), ("aud", "other"), ("exp", "0"), ("exp", "yesterday"), ("sub", "")]
)
def test_invalid_identity(app, claim, value):
    req = event("GET /images")
    req["requestContext"]["authorizer"]["jwt"]["claims"][claim] = value
    assert app.api.handle(req)["statusCode"] == 401


def test_wrong_scope_denied(app):
    app.call("GET /metrics", expected=403)
    req = event("GET /images")
    req["requestContext"]["authorizer"]["jwt"]["scopes"] = ["pixelflow/metrics"]
    assert app.api.handle(req)["statusCode"] == 403
    app.monitor.ecs.describe_services.assert_not_called()


def test_access_token_client_id_fallback(app):
    req = event("GET /health")
    claims = req["requestContext"]["authorizer"]["jwt"]["claims"]
    claims["client_id"] = claims.pop("aud")
    assert app.api.handle(req)["statusCode"] == 200
    claims["aud"] = "another-client"
    assert app.api.handle(req)["statusCode"] == 401


def test_suspend_and_health(app):
    assert app.call("GET /health") == {"status": "ok", "admission": "open"}
    app.api.admission = False
    assert app.call("GET /health")["admission"] == "suspended"
    app.call(SINGLE, file(), expected=503)
    app.api.admission = True
    service = app.monitor.ecs.describe_services.return_value["services"][0]
    service.update(desiredCount=0, runningCount=0)
    assert app.call("GET /health")["admission"] == "suspended"
    service.update(desiredCount=1, pendingCount=1)
    assert app.call("GET /health")["admission"] == "unavailable"
    app.call(SINGLE, file(), expected=503)
    app.monitor.ecs.describe_services.return_value = {"services": [], "failures": [{"reason": "MISSING"}]}
    app.call("GET /health", expected=503)
    assert app.db.scan(TableName=TABLE)["Count"] == 0


def test_operator_metrics_current_stale_missing_partial(app, monkeypatch):
    monkeypatch.setenv("OPERATOR_GROUP", "operators")
    monitor = app.monitor
    monitor.sqs = app.session.client("sqs")
    monitor.cw = app.session.client("cloudwatch")
    monitor.ecs = app.session.client("ecs")
    monitor.scaling = app.session.client("application-autoscaling")
    with (
        Stubber(monitor.sqs) as sqs,
        Stubber(monitor.cw) as cw,
        Stubber(monitor.ecs) as ecs,
        Stubber(monitor.scaling) as scaling,
    ):
        ecs.add_response(
            "describe_services", {"services": [{"runningCount": 2, "desiredCount": 3, "pendingCount": 1}]}
        )
        scaling.add_response(
            "describe_scalable_targets",
            {
                "ScalableTargets": [
                    {
                        "ServiceNamespace": "ecs",
                        "ResourceId": "service/cluster/service",
                        "ScalableDimension": "ecs:service:DesiredCount",
                        "MinCapacity": 1,
                        "MaxCapacity": 5,
                        "RoleARN": "arn:aws:iam::123456789012:role/aws-service-role/ecs.application-autoscaling.amazonaws.com/AWSServiceRoleForApplicationAutoScaling_ECSService",
                        "CreationTime": datetime.fromtimestamp(app.now.value - 3600, UTC),
                    }
                ]
            },
        )
        scaling.add_response(
            "describe_scaling_activities",
            {
                "ScalingActivities": [
                    {
                        "ServiceNamespace": "ecs",
                        "ResourceId": "service/cluster/service",
                        "ScalableDimension": "ecs:service:DesiredCount",
                        "ActivityId": "act-001",
                        "Description": "Setting desired count to 3.",
                        "Cause": "monitor alarm pixelflow-dev-backlog in state ALARM",
                        "StartTime": datetime.fromtimestamp(app.now.value - 90, UTC),
                        "EndTime": datetime.fromtimestamp(app.now.value - 60, UTC),
                        "StatusCode": "Successful",
                    }
                ]
            },
        )
        sqs.add_response(
            "get_queue_attributes",
            {
                "Attributes": {
                    "ApproximateNumberOfMessages": "48",
                    "ApproximateNumberOfMessagesNotVisible": "2",
                }
            },
        )
        sqs.add_response("get_queue_attributes", {"Attributes": {"ApproximateNumberOfMessages": "13"}})

        def point(name, value, age, status="Complete"):
            return {
                "Id": name,
                "Timestamps": [datetime.fromtimestamp(app.now.value - age, UTC)],
                "Values": [value],
                "StatusCode": status,
            }

        cw.add_response(
            "get_metric_data",
            {
                "MetricDataResults": [
                    point("cpuPercent", 79.1, 120),
                    point("memoryPercent", 9.1, 600),
                    point("runningTasks", 2, 60),
                    point("processingP95Ms", 140, 120, "PartialData"),
                ]
            },
        )
        req = event("GET /metrics")
        req["requestContext"]["authorizer"]["jwt"]["scopes"] = ["pixelflow/metrics"]
        claims = req["requestContext"]["authorizer"]["jwt"]["claims"]
        assert app.api.handle(req)["statusCode"] == 403
        claims["cognito:groups"] = "[nonoperators]"
        assert app.api.handle(req)["statusCode"] == 403
        claims["cognito:groups"] = "[operators]"
        response = app.api.handle(req)
        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        assert body["waiting"] == 48 and body["dlqVisible"] == 13 and body["inFlight"] == 2
        assert body["capacity"] == {"running": 2, "desired": 3, "pending": 1, "min": 1, "max": 5}
        assert len(body["scalingEvents"]) == 1 and body["scalingEvents"][0]["statusCode"] == "Successful"
        series = body["series"]
        assert series["imagesPerMinute"] == {"state": "missing", "points": []}
        assert series["cpuPercent"]["state"] == "current"
        assert series["memoryPercent"]["state"] == "stale"
        assert series["processingP95Ms"]["state"] == "partial"
        assert series["runningTasks"]["points"][0]["value"] == 2
        for stub in (sqs, cw, ecs, scaling):
            stub.assert_no_pending_responses()


def test_cold_start_defaults_closed_and_requires_secure_cursor_parameter(app, monkeypatch, caplog):
    settings = dict(
        AWS_REGION=REGION,
        CURSOR_PARAMETER="/local/cursor",
        DYNAMODB_TABLE=TABLE,
        INPUT_BUCKET=SOURCE,
        OUTPUT_BUCKET=OUTPUT,
        QUEUE_URL=app.monitor.queue,
        DLQ_URL=app.monitor.dlq,
        ECS_CLUSTER="test",
        ECS_SERVICE="local",
        ENVIRONMENT="test",
        JWT_ISSUER=ISSUER,
        JWT_AUDIENCE=AUDIENCE,
    )
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    for name in ("ALLOW_UPLOADS", "DAILY_UPLOAD_LIMIT"):
        monkeypatch.delenv(name, raising=False)
    secret = secrets.token_hex(32)
    param = Mock()
    param.get_parameter.return_value = {"Parameter": {"Value": secret, "Type": "String"}}
    original = app.session.client

    def client(name, **kwargs):
        return param if name == "ssm" else original(name, **kwargs)

    monkeypatch.setattr(app.session, "client", client)
    monkeypatch.setattr(api.boto3, "Session", lambda **kwargs: app.session)
    api.configured.cache_clear()
    try:
        assert api.handler(event("GET /health"), None)["statusCode"] == 503
        param.get_parameter.return_value["Parameter"]["Type"] = "SecureString"
        result = api.handler(event("GET /health"), None)
        assert json.loads(result["body"])["admission"] == "suspended"
        param.get_parameter.assert_called_with(Name="/local/cursor", WithDecryption=True)
        assert api.handler(event(SINGLE, file()), None)["statusCode"] == 503
        assert secret not in caplog.text
        monkeypatch.setenv("DAILY_UPLOAD_LIMIT", "0")
        api.configured.cache_clear()
        assert api.configured().jobs.daily_limit == 0
    finally:
        api.configured.cache_clear()
