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

    def upload(self, key: str, thumbnail: bytes) -> None:
        # A dead worker may have written S3 before it could commit DynamoDB.
        # Reuse only a byte-identical result. Never clobber a competing writer.
        checksum = b64encode(sha256(thumbnail).digest()).decode("ascii")
        target = dict(Bucket=self.target, Key=key, ExpectedBucketOwner=self.account)
        try:
            self.s3.put_object(
                **target, Body=thumbnail, ContentType="image/jpeg", IfNoneMatch="*", ChecksumSHA256=checksum
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] not in ("PreconditionFailed", "412"):
                raise
            existing = self.s3.head_object(**target, ChecksumMode="ENABLED")
            if existing.get("ChecksumSHA256") != checksum or existing.get("ContentType") != "image/jpeg":
                raise ValueError("Conflicting thumbnail already exists") from exc
