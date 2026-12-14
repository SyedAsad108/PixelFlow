"""Bounded access to the configured S3 buckets only."""

from base64 import b64encode
from contextlib import closing
from hashlib import sha256

from botocore.exceptions import ClientError

from .errors import ImageValidationError
from .queue_service import Upload


def image_id(key: str) -> str:
    return sha256(key.encode("utf-8")).hexdigest()


def thumbnail_key(key: str) -> str:
    return f"thumbnails/{image_id(key)}.jpg"


def variant_key(key: str, variant_id: str, extension: str, legacy_primary: bool = False) -> str:
    if legacy_primary:
        return thumbnail_key(key)
    return f"thumbnails/{image_id(key)}/{variant_id}.{extension}"


class Storage:
    def __init__(self, s3, source: str, target: str, account: str):
        if not source or not target or source == target:
            raise ValueError("Configure distinct input and output buckets")
        self.s3 = s3
        self.source = source
        self.target = target
        self.account = account

    def download(self, upload: Upload, limit: int) -> bytes:
        # A late event must not silently process a newer object at the same key.
        conditions = {"IfMatch": f'"{upload.etag}"'} if upload.etag else {}
        response = self.s3.get_object(
            Bucket=self.source,
            Key=upload.key,
            ExpectedBucketOwner=self.account,
            **conditions,
        )
        with closing(response["Body"]) as stream:
            if response["ContentLength"] > limit:
                raise ImageValidationError("BYTE_LIMIT", "S3 object exceeds input byte limit")
            data = stream.read(limit + 1)
            if len(data) != response["ContentLength"]:
                raise OSError("Incomplete S3 download")
            return data

    def upload_variant(self, key: str, body: bytes, content_type: str = "image/jpeg") -> bool:
        # A dead worker may have written S3 before it could commit DynamoDB.
        # Reuse only a byte-identical result. Never clobber a competing writer.
        checksum = b64encode(sha256(body).digest()).decode("ascii")
        target = dict(Bucket=self.target, Key=key, ExpectedBucketOwner=self.account)
        try:
            self.s3.put_object(
                **target, Body=body, ContentType=content_type, IfNoneMatch="*", ChecksumSHA256=checksum
            )
            return False
        except ClientError as exc:
            if exc.response["Error"]["Code"] not in ("PreconditionFailed", "412"):
                raise
            existing = self.s3.head_object(**target, ChecksumMode="ENABLED")
            observed = existing.get("ChecksumSHA256")
            if not observed:
                hdr_hex = (
                    existing.get("ResponseMetadata", {}).get("HTTPHeaders", {}).get("x-amz-content-sha256")
                )
                if isinstance(hdr_hex, str) and len(hdr_hex) == 64:
                    observed = b64encode(bytes.fromhex(hdr_hex)).decode("ascii")
            if observed != checksum or existing.get("ContentType") != content_type:
                raise ValueError("Conflicting thumbnail already exists") from exc
            return True

    def upload(self, key: str, thumbnail: bytes, content_type: str = "image/jpeg") -> None:
        self.upload_variant(key, thumbnail, content_type)
