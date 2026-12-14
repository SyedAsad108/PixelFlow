"""Conditional transitions for one DynamoDB item per immutable input key."""

import time
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer

from .queue_service import Upload
from .storage_service import image_id, thumbnail_key


def encode(values: dict) -> dict:
    serializer = TypeSerializer()
    return {key: serializer.serialize(value) for key, value in values.items()}


def decode(item: dict) -> dict:
    serializer = TypeDeserializer()
    return {key: serializer.deserialize(value) for key, value in item.items()}


def timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def batch_id(key: str) -> str:
    # Canonical upload path: uploads/<unique batch>/<unique file>.
    parts = key.split("/", 2)
    if len(parts) == 3 and parts[0] == "uploads" and parts[1]:
        return parts[1]
    return f"single-{image_id(key)}"


@dataclass(frozen=True)
class Claim:
    image_id: str
    token: str
    recovered_lease: bool = False
    transform: dict | None = None
    correlation_id: str | None = None


class JobStore:
    """Use a thread-safe low-level client so the heartbeat can renew a lease."""

    def __init__(self, client, table: str, source: str, target: str, lease_seconds: int):
        self.client = client
        self.table = table
        self.source = source
        self.target = target
        self.lease_seconds = lease_seconds

    def get(self, identity: str) -> dict:
        response = self.client.get_item(
            TableName=self.table,
            Key=encode({"imageId": identity}),
            ConsistentRead=True,
        )
        return decode(response.get("Item", {}))

    def batch(self, batch: str):
        query = dict(
            TableName=self.table,
            IndexName="batchId-index",
            KeyConditionExpression="batchId = :batch",
            ExpressionAttributeValues=encode({":batch": batch}),
        )
        for page in self.client.get_paginator("query").paginate(**query):
            for item in page["Items"]:
                yield decode(item)

    def register(self, upload: Upload) -> str:
        identity = image_id(upload.key)
        initial = {
            "imageId": identity,
            "batchId": batch_id(upload.key),
            "originalBucket": self.source,
            "originalKey": upload.key,
            "filename": upload.key.rsplit("/", 1)[-1],
            "createdAt": timestamp(),
            "status": "PENDING",
            "attempts": 0,
        }
        if upload.etag:
            initial["originalETag"] = upload.etag
        if upload.uploaded_at:
            initial["uploadedAt"] = upload.uploaded_at
        if upload.size is not None:
            initial["originalSize"] = upload.size
        try:
            self.client.put_item(
                TableName=self.table,
                Item=encode(initial),
                ConditionExpression="attribute_not_exists(imageId)",
            )
        except self.client.exceptions.ConditionalCheckFailedException:
            # Never reset a completed, failed or currently owned job.
            current = self.get(identity)
            if (
                current.get("originalKey") != upload.key
                or current.get("originalBucket") != self.source
                or (upload.etag and current.get("originalETag", upload.etag) != upload.etag)
            ):
                raise ValueError("An existing job refers to another object")
        return identity

    def _update(self, identity, expression, condition, values, names=None, return_values="NONE"):
        kwargs = dict(
            TableName=self.table,
            Key=encode({"imageId": identity}),
            UpdateExpression=expression,
            ConditionExpression=condition,
            ExpressionAttributeNames={"#s": "status", **(names or {})},
            ExpressionAttributeValues=encode(values),
        )
        if return_values != "NONE":
            kwargs["ReturnValues"] = return_values
        return self.client.update_item(**kwargs)

    def claim(self, upload: Upload, worker_id: str, receive_count: int) -> Claim | None:
        """None means already completed. A busy claim raises and must not be acknowledged."""
        identity = self.register(upload)
        token = uuid4().hex
        now = int(time.time())
        values = {
            ":pending": "PENDING",
            ":retry": "RETRYING",
            ":working": "PROCESSING",
            ":now": now,
            ":expiry": now + self.lease_seconds,
            ":token": token,
            ":worker": worker_id,
            ":started": timestamp(),
            ":count": receive_count,
            ":one": 1,
        }
        updates = [
            "#s = :working",
            "workerId = :worker",
            "claimToken = :token",
            "leaseUntil = :expiry",
            "processingStartedAt = :started",
            "lastAttemptAt = :started",
            "sqsReceiveCount = :count",
        ]
        condition = "(#s IN (:pending, :retry) OR (#s = :working AND leaseUntil <= :now))"
        if upload.etag:
            condition += " AND (attribute_not_exists(originalETag) OR originalETag = :tag)"
            updates.append("originalETag = :tag")
            values[":tag"] = upload.etag
        if upload.uploaded_at:
            updates.append("uploadedAt = if_not_exists(uploadedAt, :uploaded)")
            values[":uploaded"] = upload.uploaded_at
        try:
            updated = self._update(
                identity,
                "SET " + ", ".join(updates) + " ADD attempts :one",
                condition,
                values,
                return_values="ALL_NEW",
            )
        except self.client.exceptions.ConditionalCheckFailedException:
            current = self.get(identity)
            if current.get("status") == "COMPLETED" and (
                not upload.etag or current.get("originalETag") == upload.etag
            ):
                return None
            raise
        attrs = decode((updated or {}).get("Attributes", {}))
        attempts = int(attrs.get("attempts", 1))
        recovered = attempts > 1 and "errorCode" not in attrs and "retriedAt" not in attrs
        raw_transform = attrs.get("transform")
        return Claim(
            identity,
            token,
            recovered_lease=recovered,
            transform=raw_transform if isinstance(raw_transform, dict) else None,
            correlation_id=attrs.get("correlationId")
            if isinstance(attrs.get("correlationId"), str)
            else None,
        )

    def _owned_update(self, claim: Claim, fields: dict, remove=()):
        # Every renewal, success and failure is fenced by the same token and time check.
        values = {":working": "PROCESSING", ":token": claim.token, ":now": int(time.time())}
        names, assignments = {}, []
        for index, (name, value) in enumerate(fields.items()):
            names[f"#f{index}"] = name
            values[f":v{index}"] = value
            assignments.append(f"#f{index} = :v{index}")
        expression = "SET " + ", ".join(assignments)
        if remove:
            expression += " REMOVE " + ", ".join(remove)
        self._update(
            claim.image_id,
            expression,
            "#s = :working AND claimToken = :token AND leaseUntil > :now",
            values,
            names,
        )

    def renew(self, claim: Claim):
        self._owned_update(claim, {"leaseUntil": int(time.time()) + self.lease_seconds})

    def complete(
        self, claim: Claim, upload: Upload, metadata: dict, thumbnail_key_override: str | None = None
    ):
        self._owned_update(
            claim,
            {
                **metadata,
                "status": "COMPLETED",
                "completedAt": timestamp(),
                "thumbnailBucket": self.target,
                "thumbnailKey": thumbnail_key_override or thumbnail_key(upload.key),
            },
            ("claimToken", "leaseUntil", "errorCode", "errorStage", "failureType"),
        )

    def retry(self, claim: Claim, stage: str, error: str, failure_type: str | None = None):
        fields: dict = {
            "status": "RETRYING",
            "errorStage": stage,
            "errorCode": error,
        }
        if failure_type:
            fields["failureType"] = failure_type
        self._owned_update(
            claim,
            fields,
            ("claimToken", "leaseUntil"),
        )

    def reconcile(self, upload: Upload, message_id: str) -> str:
        """Only an observed DLQ event may mark an unfinished, unowned job FAILED."""
        identity = self.register(upload)
        return self.reconcile_registered(identity, message_id)

    def reconcile_registered(
        self,
        identity: str,
        message_id: str,
        *,
        archive_key: str | None = None,
        failure_type: str | None = None,
    ) -> str:
        """An observer can update an existing job without permission to create rows."""
        set_parts = [
            "#s = :failed",
            "failedAt = :at",
            "dlqMessageId = :message",
            "errorCode = if_not_exists(errorCode, :reason)",
        ]
        values: dict = {
            ":failed": "FAILED",
            ":at": timestamp(),
            ":message": message_id,
            ":reason": "RECEIVE_LIMIT",
            ":pending": "PENDING",
            ":retry": "RETRYING",
            ":working": "PROCESSING",
            ":now": int(time.time()),
        }
        if archive_key:
            set_parts.extend(["dlqArchiveKey = :archive", "dlqArchivedAt = :at"])
            values[":archive"] = archive_key
        if failure_type:
            set_parts.append("failureType = if_not_exists(failureType, :ftype)")
            values[":ftype"] = failure_type
        try:
            self._update(
                identity,
                "SET " + ", ".join(set_parts) + " REMOVE claimToken, leaseUntil",
                "#s IN (:pending, :retry) OR (#s = :working AND leaseUntil <= :now)",
                values,
            )
            return "FAILED"
        except self.client.exceptions.ConditionalCheckFailedException:
            return self.get(identity)["status"]
