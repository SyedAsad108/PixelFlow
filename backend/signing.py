"""Private S3 transfers. No image bytes or signed URLs are persisted by the API."""

import base64
from urllib.parse import parse_qs, urlsplit

from botocore.exceptions import ClientError

from worker.storage_service import image_id, thumbnail_key

from .contracts import LIMIT, Problem, iso, require


class Transfers:
    def __init__(self, s3, source, output):
        if not source or not output or source == output:
            raise ValueError("Distinct buckets required")
        self.s3, self.source, self.output = s3, source, output

    def upload(self, job, now):
        result = {"imageId": job["imageId"], "batchId": job["batchId"], "status": job["status"]}
        remaining = int(job["uploadUntil"]) - now
        seconds = min(300, int(remaining))
        if job["status"] != "PENDING" or seconds < 1:
            return dict(result, upload=None)
        key = job["originalKey"]
        require(
            job["originalBucket"] == self.source
            and key.startswith(f"uploads/{job['batchId']}/")
            and image_id(key) == job["imageId"],
            409,
            "OBJECT_MISMATCH",
        )
        # A replay can read a row saved under an older policy. Never sign it blindly.
        size = job["originalSize"]
        require(1 <= size <= LIMIT and size == int(size), 413, "BYTE_LIMIT")
        checksum = base64.b64encode(bytes.fromhex(job["checksum"])).decode()
        headers = {
            "Content-Type": job["contentType"],
            "If-None-Match": "*",
            "x-amz-checksum-sha256": checksum,
        }
        url = self.s3.generate_presigned_url(
            "put_object",
            ExpiresIn=seconds,
            Params={
                "Bucket": self.source,
                "Key": key,
                "ContentType": job["contentType"],
                "ContentLength": int(job["originalSize"]),
                "ChecksumSHA256": checksum,
                "IfNoneMatch": "*",
            },
        )
        # Reject an SDK or endpoint configuration that silently drops a constraint.
        parts = urlsplit(url)
        signed = set(parse_qs(parts.query).get("X-Amz-SignedHeaders", [""])[0].split(";"))
        required = {"host", "content-length", *(h.lower() for h in headers)}
        require(parts.scheme == "https" and required <= signed, 503, "SIGNING_UNAVAILABLE")
        return dict(
            result,
            upload={
                "url": url,
                "expiresAt": iso(now + seconds),
                "headers": headers,
                "contentLength": int(job["originalSize"]),
            },
        )

    def download(self, job, now, variant_id=None):
        require(job["status"] == "COMPLETED", 409, "THUMBNAIL_NOT_READY")
        require(image_id(job["originalKey"]) == job["imageId"], 409, "OBJECT_MISMATCH")
        if variant_id is not None:
            variants = job.get("variants")
            variant = variants.get(variant_id) if isinstance(variants, dict) else None
            if not isinstance(variant, dict):
                raise Problem(404, "VARIANT_NOT_FOUND")
            key = variant.get("key", "")
            expected_type = variant.get("contentType", "")
            require(
                variant.get("bucket") == self.output
                and key.startswith(f"thumbnails/{job['imageId']}/")
                and expected_type in {"image/jpeg", "image/png", "image/webp"},
                409,
                "OBJECT_MISMATCH",
            )
            allowed_types = {expected_type}
        elif isinstance(job.get("variants"), dict) and job.get("variants"):
            key = job.get("thumbnailKey") or thumbnail_key(job["originalKey"])
            require(
                job.get("thumbnailBucket") == self.output
                and (
                    key == thumbnail_key(job["originalKey"])
                    or key.startswith(f"thumbnails/{job['imageId']}/")
                ),
                409,
                "OBJECT_MISMATCH",
            )
            allowed_types = {"image/jpeg", "image/png", "image/webp"}
        else:
            key = thumbnail_key(job["originalKey"])
            require(
                job.get("thumbnailBucket") == self.output and job.get("thumbnailKey") == key,
                409,
                "OBJECT_MISMATCH",
            )
            allowed_types = {"image/jpeg"}
        params = {"Bucket": self.output, "Key": key}
        try:
            obj = self.s3.head_object(**params)
        except ClientError as exc:
            if exc.response["Error"]["Code"] in {"404", "NoSuchKey", "NotFound"}:
                raise Problem(410, "THUMBNAIL_EXPIRED") from None
            raise
        require(obj.get("ContentType") in allowed_types and obj["ContentLength"] > 0, 409, "OBJECT_MISMATCH")
        url = self.s3.generate_presigned_url("get_object", Params=params, ExpiresIn=120)
        require(url.startswith("https://"), 503, "SIGNING_UNAVAILABLE")
        return {"url": url, "expiresAt": iso(now + 120)}
