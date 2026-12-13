"""Real encoded input and signing, simulated storage and API gateway."""

from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest

from backend.contracts import Problem
from backend.signing import Transfers
from scripts.boundary_images import LIMIT, jpeg
from worker.config import ImageConfig
from worker.image_processor import ImageValidationError, process_image
from .conftest import BATCH, DETAIL, OUTPUT, SINGLE, SOURCE, file
from .test_journey import process


@pytest.mark.parametrize("size", [26_214_399, 26_214_400])
def test_api_signed_size_to_worker(app, size):
    data = jpeg(size)
    with patch.object(app.s3, "generate_presigned_url", wraps=app.s3.generate_presigned_url) as signer:
        ticket = app.call(SINGLE, file(data), expected=201)
        params = signer.call_args.kwargs["Params"]
        assert params["ContentLength"] == ticket["upload"]["contentLength"] == size
        query = parse_qs(urlsplit(ticket["upload"]["url"]).query)
        signed = set(query["X-Amz-SignedHeaders"][0].split(";"))
        assert {"content-length", "if-none-match", "content-type", "x-amz-checksum-sha256"} <= signed
    results, _, _ = process(app, ticket, data, 1)
    assert results == [True]
    row = app.call(DETAIL, path={"imageId": ticket["imageId"]})
    assert row["status"] == "COMPLETED" and row["originalSize"] == size
    assert row["originalWidth"] * row["originalHeight"] == 16_000_000


def test_oversized_disguised_payload_and_batch(app):
    data = jpeg(LIMIT + 1)
    for descriptor in [file(data), file(data, "fake.png", "image/png")]:
        app.call(SINGLE, descriptor, expected=413)
        app.call(BATCH, {"files": [file(), descriptor]}, expected=413)
    with pytest.raises(ImageValidationError) as e:
        process_image(data)
    assert e.value.code == "BYTE_LIMIT"
    # Direct S3 writers can bypass ticket issuance. The bounded reader must still reject.
    ticket = app.call(SINGLE, file(), expected=201)
    result, queue, _ = process(app, ticket, data, 1)
    assert result == [False]
    queue.delete_message.assert_not_called()
    assert app.jobs.get(ticket["imageId"])["errorCode"] == "BYTE_LIMIT"
    assert app.s3.list_objects_v2(Bucket=OUTPUT)["KeyCount"] == 0


@pytest.mark.parametrize("kind", ["PIXEL_LIMIT", "INVALID_IMAGE"])
def test_descriptor_cannot_establish_content_validity(app, kind):
    data = jpeg(1_000_000, (4000, 4001)) if kind == "PIXEL_LIMIT" else b"corrupt"
    ticket = app.call(SINGLE, file(data), expected=201)
    result, queue, _ = process(app, ticket, data, 1)
    assert result == [False]
    queue.delete_message.assert_not_called()
    assert app.jobs.get(ticket["imageId"])["errorCode"] == kind
    assert app.s3.list_objects_v2(Bucket=OUTPUT)["KeyCount"] == 0


def test_never_sign_oversize_legacy_row_or_unsigned_length(app):
    ticket = app.call(SINGLE, file(), expected=201)
    row = app.jobs.get(ticket["imageId"])
    transfer = Transfers(app.s3, SOURCE, OUTPUT)
    with patch.object(app.s3, "generate_presigned_url", return_value="https://example.invalid/") as sign:
        with pytest.raises(Problem, match="BYTE_LIMIT"):
            transfer.upload(dict(row, originalSize=LIMIT + 1), app.now.value)
        sign.assert_not_called()
        with pytest.raises(Problem, match="SIGNING_UNAVAILABLE"):
            transfer.upload(row, app.now.value)


@pytest.mark.parametrize("key,value", [("MAX_IMAGE_BYTES", LIMIT + 1), ("MAX_IMAGE_PIXELS", 16_000_001)])
def test_env_cannot_relax_safety_caps(monkeypatch, key, value):
    monkeypatch.setenv(key, str(value))
    with pytest.raises(ValueError):
        ImageConfig.from_env()
