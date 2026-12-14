import hashlib
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit
from unittest.mock import Mock

from openapi_spec_validator import validate

from backend.api import ROUTES
from .conftest import SINGLE, file


def test_openapi_contract_and_dispatch_agree(contract):
    validate(contract)
    routes = {
        f"{method.upper()} {path}" for path, operations in contract["paths"].items() for method in operations
    }
    assert routes == ROUTES and len(routes) == 13
    assert contract["security"] == [{"jwt": ["pixelflow/images"]}]
    assert contract["paths"]["/metrics"]["get"]["security"] == [{"jwt": ["pixelflow/metrics"]}]


def test_signed_url_ttl_and_payload_binding(app):
    ticket = app.call(SINGLE, file(), expected=201)
    row = app.jobs.get(ticket["imageId"])

    def signature(job):
        transfer = app.api.transfers.upload(job, app.now.value)["upload"]
        return parse_qs(urlsplit(transfer["url"]).query)

    original = signature(row)
    assert original["X-Amz-Expires"] == ["300"]
    assert original["X-Amz-Date"] == [datetime.fromtimestamp(app.now.value, UTC).strftime("%Y%m%dT%H%M%SZ")]
    for mutation in (
        {"originalSize": 4},
        {"contentType": "image/png"},
        {"checksum": hashlib.sha256(b"xyz").hexdigest()},
    ):
        assert signature(dict(row, **mutation))["X-Amz-Signature"] != original["X-Amz-Signature"]
    app.now.value += 3590
    assert signature(row)["X-Amz-Expires"] == ["10"]
    app.now.value += 10
    assert app.api.transfers.upload(row, app.now.value)["upload"] is None


def test_simultaneous_reservation_loser_recovers_existing_ticket(app, monkeypatch):
    ticket = app.call(SINGLE, file(), expected=201)
    original = app.jobs.get
    reads = []

    def stale_once(identity):
        reads.append(identity)
        return {} if len(reads) == 1 else original(identity)

    monkeypatch.setattr(app.jobs, "get", stale_once)
    duplicate = app.call(SINGLE, file())
    assert reads[0] == reads[1]
    assert duplicate["imageId"] == ticket["imageId"]
    assert len(app.call("GET /images")["items"]) == 1


def test_unexpected_errors_do_not_leak_details(app, monkeypatch, caplog):
    monkeypatch.setattr(app.jobs, "gallery", Mock(side_effect=RuntimeError("sensitive details")))
    assert app.call("GET /images", expected=500) == {"code": "INTERNAL_ERROR"}
    assert "sensitive details" not in caplog.text
