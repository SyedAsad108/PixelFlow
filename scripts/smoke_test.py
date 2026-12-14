"""Functional end-to-end smoke test for PixelFlow (API or direct S3->SQS->ECS->DDB path)."""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import time
import urllib.error
import urllib.request
import uuid
from contextlib import contextmanager
from typing import Any

import boto3
from botocore.config import Config
from PIL import Image, ImageDraw

from worker.storage_service import image_id, thumbnail_key


def build_smoke_image(width: int = 320, height: int = 240, fmt: str = "PNG") -> bytes:
    """Create a deterministic in-memory test image with EXIF metadata to verify stripping."""
    canvas = Image.new("RGB", (width, height), (18, 36, 68))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle([20, 20, width - 20, height - 20], outline=(96, 165, 250), width=4)
    draw.ellipse([width // 4, height // 4, (3 * width) // 4, (3 * height) // 4], fill=(139, 92, 246))
    exif = Image.Exif()
    exif[0x0131] = "PixelFlowSmokeProbe"
    buf = io.BytesIO()
    save_kwargs: dict[str, Any] = {"format": fmt}
    if fmt == "JPEG":
        save_kwargs.update(quality=92, exif=exif.tobytes())
    elif fmt == "PNG":
        from PIL.PngImagePlugin import PngInfo

        info = PngInfo()
        info.add_text("Software", "PixelFlowSmokeProbe")
        save_kwargs["pnginfo"] = info
    canvas.save(buf, **save_kwargs)
    return buf.getvalue()


def validate_output_image(
    data: bytes,
    *,
    expected_formats: set[str] | None = None,
    max_width: int = 300,
    max_height: int = 300,
) -> dict[str, Any]:
    """Validate rendered output dimensions, format, and stripped EXIF/text metadata."""
    if not data:
        raise RuntimeError("Downloaded thumbnail payload is empty")
    with Image.open(io.BytesIO(data)) as img:
        img.load()
        fmt = img.format or ""
        allowed = expected_formats or {"JPEG"}
        if fmt not in allowed:
            raise RuntimeError(f"Unexpected thumbnail format {fmt!r}; expected {sorted(allowed)}")
        if img.width < 1 or img.height < 1 or img.width > max_width or img.height > max_height:
            raise RuntimeError(
                f"Thumbnail dimensions {img.width}x{img.height} out of bounds (<= {max_width}x{max_height})"
            )
        if img.getexif():
            raise RuntimeError("Output thumbnail retained EXIF metadata")
        if img.info.get("Software"):
            raise RuntimeError("Output thumbnail retained Software metadata tag")
        return {
            "format": fmt,
            "width": img.width,
            "height": img.height,
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }


@contextmanager
def temporary_worker_capacity(
    ecs: Any, cluster: str, service: str, *, scale_if_zero: bool, timeout: int = 180
):
    """If ECS desiredCount is 0 and scale_if_zero is True, temporarily wake 1 task and restore on exit."""
    if not scale_if_zero or ecs is None:
        yield {"adjusted": False}
        return
    desc = ecs.describe_services(cluster=cluster, services=[service])
    svc = desc["services"][0]
    original_desired = int(svc["desiredCount"])
    adjusted = False
    try:
        if original_desired == 0:
            ecs.update_service(cluster=cluster, service=service, desiredCount=1)
            adjusted = True
            deadline = time.monotonic() + timeout
            while True:
                cur = ecs.describe_services(cluster=cluster, services=[service])["services"][0]
                if int(cur["runningCount"]) >= 1:
                    break
                if time.monotonic() >= deadline:
                    raise RuntimeError("Timed out waiting for zero-capacity smoke worker task to run")
                time.sleep(5)
        yield {"adjusted": adjusted, "originalDesired": original_desired}
    finally:
        if adjusted:
            ecs.update_service(cluster=cluster, service=service, desiredCount=original_desired)


def _http_json(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: Any = None,
    timeout: int = 20,
) -> tuple[int, dict[str, Any]]:
    payload = None if body is None else json.dumps(body).encode("utf-8")
    req_headers = dict(headers or {})
    if payload is not None:
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=payload, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} on {method} {url}: {detail}") from exc


def run_api_smoke(
    api_origin: str,
    access_token: str,
    *,
    timeout_seconds: int = 180,
    s3_cleanup: tuple[Any, str, str] | None = None,
    transform: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run full authenticated API -> Presigned PUT -> Worker -> DDB -> Thumbnail GET smoke check."""
    started = time.monotonic()
    raw = build_smoke_image(width=320, height=240, fmt="PNG")
    digest_hex = hashlib.sha256(raw).hexdigest()
    req_id = f"smoke-{uuid.uuid4().hex[:20]}"
    auth = {"Authorization": f"Bearer {access_token}"}
    body: dict[str, Any] = {
        "filename": f"smoke-{uuid.uuid4().hex[:8]}.png",
        "contentType": "image/png",
        "size": len(raw),
        "sha256": digest_hex,
    }
    if transform is not None:
        body["transform"] = transform

    input_key = ""
    thumb_key = ""
    job_id = ""
    batch_id = ""
    try:
        _, ticket = _http_json(
            f"{api_origin.rstrip('/')}/uploads",
            method="POST",
            headers={**auth, "Idempotency-Key": req_id},
            body=body,
        )
        job_id = str(ticket["imageId"])
        batch_id = str(ticket["batchId"])
        input_key = str(ticket["key"])
        upload = ticket["upload"]
        put_headers = dict(upload["headers"])
        put_req = urllib.request.Request(upload["url"], data=raw, headers=put_headers, method="PUT")
        with urllib.request.urlopen(put_req, timeout=30) as put_resp:
            if put_resp.status not in (200, 204):
                raise RuntimeError(f"Unexpected S3 PUT status {put_resp.status}")
        _http_json(
            f"{api_origin.rstrip('/')}/batches/{batch_id}",
            method="POST",
            headers={**auth, "Idempotency-Key": f"confirm-{uuid.uuid4().hex[:20]}"},
            body={"uploadedIds": [job_id], "failedIds": []},
        )

        deadline = time.monotonic() + timeout_seconds
        job_row: dict[str, Any] = {}
        while True:
            _, job_row = _http_json(f"{api_origin.rstrip('/')}/images/{job_id}", headers=auth)
            status = job_row.get("status")
            if status == "COMPLETED":
                break
            if status in ("FAILED", "UPLOAD_FAILED", "EXPIRED"):
                raise RuntimeError(f"Smoke job failed in state {status}: {job_row.get('errorCode')}")
            if time.monotonic() >= deadline:
                raise RuntimeError(f"Timed out waiting for smoke job {job_id}; last status={status}")
            time.sleep(2)

        thumb_key = str(job_row.get("thumbnailKey") or thumbnail_key(input_key))
        _, dl = _http_json(f"{api_origin.rstrip('/')}/images/{job_id}/thumbnail", headers=auth)
        with urllib.request.urlopen(urllib.request.Request(dl["url"], method="GET"), timeout=30) as dl_resp:
            out_bytes = dl_resp.read()
        thumb_meta = validate_output_image(out_bytes)
        return {
            "mode": "api",
            "status": "PASSED",
            "batchId": batch_id,
            "imageId": job_id,
            "inputKey": input_key,
            "thumbnailKey": thumb_key,
            "durationSeconds": round(time.monotonic() - started, 3),
            "verifiedOutput": thumb_meta,
        }
    finally:
        if s3_cleanup is not None:
            s3, in_bucket, out_bucket = s3_cleanup
            for b, k in ((in_bucket, input_key), (out_bucket, thumb_key)):
                if b and k:
                    try:
                        s3.delete_object(Bucket=b, Key=k)
                    except Exception:
                        pass


def run_direct_smoke(
    s3: Any,
    ddb: Any,
    table: str,
    input_bucket: str,
    output_bucket: str,
    *,
    timeout_seconds: int = 180,
) -> dict[str, Any]:
    """Run direct S3 -> SQS -> ECS -> DDB -> S3 output smoke check with full cleanup."""
    started = time.monotonic()
    raw = build_smoke_image(width=320, height=240, fmt="PNG")
    batch = f"smoke-{uuid.uuid4().hex[:24]}"
    key = f"uploads/{batch}/probe.png"
    img_id = image_id(key)
    out_key = thumbnail_key(key)
    cleanup_status = {"inputDeleted": False, "outputDeleted": False}
    try:
        s3.put_object(Bucket=input_bucket, Key=key, Body=raw, ContentType="image/png", IfNoneMatch="*")
        deadline = time.monotonic() + timeout_seconds
        item: dict[str, Any] = {}
        while True:
            resp = ddb.get_item(TableName=table, Key={"imageId": {"S": img_id}}, ConsistentRead=True)
            item = resp.get("Item") or {}
            status = item.get("status", {}).get("S")
            if status == "COMPLETED":
                break
            if status == "FAILED":
                err = item.get("errorCode", {}).get("S", "FAILED")
                raise RuntimeError(f"Smoke job failed in DynamoDB: {err}")
            if time.monotonic() >= deadline:
                raise RuntimeError(f"Timed out waiting for {img_id} completion; status={status}")
            time.sleep(2)

        actual_out_key = item.get("thumbnailKey", {}).get("S") or out_key
        head = s3.head_object(Bucket=output_bucket, Key=actual_out_key, ChecksumMode="ENABLED")
        out_bytes = s3.get_object(Bucket=output_bucket, Key=actual_out_key)["Body"].read()
        thumb_meta = validate_output_image(out_bytes)
        expected_b64 = base64.b64encode(bytes.fromhex(thumb_meta["sha256"])).decode("ascii")
        if head.get("ChecksumSHA256") and head["ChecksumSHA256"] != expected_b64:
            raise RuntimeError("S3 output ChecksumSHA256 mismatch")
        return {
            "mode": "direct",
            "status": "PASSED",
            "batchId": batch,
            "imageId": img_id,
            "inputKey": key,
            "thumbnailKey": actual_out_key,
            "durationSeconds": round(time.monotonic() - started, 3),
            "verifiedOutput": thumb_meta,
            "cleanup": cleanup_status,
        }
    finally:
        for flag, b, k in (
            ("inputDeleted", input_bucket, key),
            ("outputDeleted", output_bucket, out_key),
        ):
            try:
                s3.delete_object(Bucket=b, Key=k)
                cleanup_status[flag] = True
            except Exception:
                pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("api", "direct"), default="direct")
    parser.add_argument("--api-origin", default=os.getenv("PIXELFLOW_API_ORIGIN", ""))
    parser.add_argument("--token-env", default="SMOKE_ACCESS_TOKEN")
    parser.add_argument("--region", default=os.getenv("AWS_REGION", "ap-south-1"))
    parser.add_argument("--input-bucket", default=os.getenv("INPUT_BUCKET", ""))
    parser.add_argument("--output-bucket", default=os.getenv("OUTPUT_BUCKET", ""))
    parser.add_argument("--table", default=os.getenv("DYNAMODB_TABLE", ""))
    parser.add_argument("--cluster", default=os.getenv("ECS_CLUSTER", "pixelflow-dev"))
    parser.add_argument("--service", default=os.getenv("ECS_SERVICE", "pixelflow-dev-worker"))
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--scale-if-zero", action="store_true")
    parser.add_argument("--report-out", default="")
    args = parser.parse_args(argv)

    cfg = Config(connect_timeout=5, read_timeout=15, retries={"total_max_attempts": 3})
    session = boto3.Session(region_name=args.region)
    ecs = session.client("ecs", config=cfg) if args.scale_if_zero else None
    s3 = session.client("s3", config=cfg)

    with temporary_worker_capacity(ecs, args.cluster, args.service, scale_if_zero=args.scale_if_zero) as cap:
        if args.mode == "api":
            token = os.environ.get(args.token_env, "").strip()
            if not args.api_origin or not token:
                raise RuntimeError("API smoke mode requires --api-origin and populated token env var")
            cleanup = (
                (s3, args.input_bucket, args.output_bucket)
                if args.input_bucket and args.output_bucket
                else None
            )
            report = run_api_smoke(args.api_origin, token, timeout_seconds=args.timeout, s3_cleanup=cleanup)
        else:
            if not (args.input_bucket and args.output_bucket and args.table):
                raise RuntimeError(
                    "Direct smoke mode requires INPUT_BUCKET, OUTPUT_BUCKET, and DYNAMODB_TABLE"
                )
            ddb = session.client("dynamodb", config=cfg)
            report = run_direct_smoke(
                s3,
                ddb,
                args.table,
                args.input_bucket,
                args.output_bucket,
                timeout_seconds=args.timeout,
            )
    report["capacityAdjustment"] = cap
    encoded = json.dumps(report, indent=2)
    print(encoded)
    if args.report_out:
        with open(args.report_out, "w", encoding="utf-8") as fh:
            fh.write(encoded + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
