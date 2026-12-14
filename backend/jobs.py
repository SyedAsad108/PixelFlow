"""Atomic reservations and tenant-scoped queries against the worker's jobs table."""

import json
import re
from collections import Counter
from uuid import uuid4

from botocore.exceptions import ClientError

from worker.database import decode, encode
from worker.errors import classify_failure
from worker.storage_service import image_id

from .contracts import STATUSES, Problem, digest, iso, public_job, require

MAX_BATCH = 10000
UPLOAD_WINDOW = 3600


class Jobs:
    def __init__(self, db, table, bucket, cursors, daily_limit):
        self.db, self.table, self.bucket = db, table, bucket
        self.cursors, self.daily_limit = cursors, daily_limit
        if not 0 <= daily_limit <= 2000:
            raise ValueError("Invalid daily upload limit")

    def get(self, key):
        result = self.db.get_item(TableName=self.table, Key=encode({"imageId": key}), ConsistentRead=True)
        return decode(result.get("Item", {}))

    def owned(self, owner, identity):
        row = self.get(identity)
        require(row.get("ownerId") == owner, 404, "NOT_FOUND")
        return row

    def put(self, item):
        return {
            "Put": {
                "TableName": self.table,
                "Item": encode(item),
                "ConditionExpression": "attribute_not_exists(imageId)",
            }
        }

    def quota(self, owner, now, count):
        day = int(now // 86400)
        require(count <= self.daily_limit, 429, "DAILY_LIMIT")
        return {
            "Update": {
                "TableName": self.table,
                "Key": encode({"imageId": f"quota:{owner}:{day}"}),
                "UpdateExpression": "SET expiresAt = :expires ADD issued :n",
                "ConditionExpression": "attribute_not_exists(issued) OR issued <= :remaining",
                "ExpressionAttributeValues": encode(
                    {":n": count, ":remaining": self.daily_limit - count, ":expires": (day + 2) * 86400}
                ),
            }
        }

    def replay(self, receipt, owner, fingerprint, now):
        require(receipt["fingerprint"] == fingerprint, 409, "IDEMPOTENCY_CONFLICT")
        rows = [self.owned(owner, key) for key in receipt["jobIds"]]
        # Re-sign only outstanding jobs and charge renewals against the same quota.
        count = sum(row["status"] == "PENDING" and now < row["uploadUntil"] for row in rows)
        if self.daily_limit and count:
            update = self.quota(owner, now, count)["Update"]
            try:
                self.db.update_item(**update)
            except self.db.exceptions.ConditionalCheckFailedException:
                raise Problem(429, "DAILY_LIMIT") from None
        return rows

    def reserve(self, owner, request_id, files, batch, now, transform=None):
        receipt_id = "request:" + digest([owner, request_id])
        fingerprint = digest([files, batch, transform] if transform is not None else [files, batch])
        receipt = self.get(receipt_id)
        if receipt:
            return self.replay(receipt, owner, fingerprint, now), False

        group = batch or uuid4().hex
        anchor_id = "batch:" + group
        if batch:
            self.owned(owner, anchor_id)
        rows = []
        for file in files:
            key = f"uploads/{group}/{uuid4().hex}"
            identity = image_id(key)
            item = {
                "imageId": identity,
                "batchId": group,
                "ownerId": owner,
                "correlationId": digest([owner, group, identity])[:16],
                "createdOrder": f"{iso(now)}#{identity}",
                "createdAt": iso(now),
                "status": "PENDING",
                "attempts": 0,
                "uploadUntil": int(now) + UPLOAD_WINDOW,
                "originalKey": key,
                "originalBucket": self.bucket,
                "filename": file["filename"],
                "contentType": file["contentType"],
                "originalSize": file["size"],
                "checksum": file["sha256"],
            }
            if transform is not None:
                item["transform"] = transform
            rows.append(item)
        # Control rows deliberately omit batchId and createdOrder, so both
        # sparse indexes contain only actual jobs.
        anchor = self.put({"imageId": anchor_id, "ownerId": owner, "jobCount": len(files)})
        if batch:
            anchor = {
                "Update": {
                    "TableName": self.table,
                    "Key": encode({"imageId": anchor_id}),
                    "UpdateExpression": "ADD jobCount :n",
                    "ConditionExpression": "ownerId = :owner AND jobCount <= :room",
                    "ExpressionAttributeValues": encode(
                        {":n": len(files), ":owner": owner, ":room": MAX_BATCH - len(files)}
                    ),
                }
            }
        receipt = self.put(
            {"imageId": receipt_id, "fingerprint": fingerprint, "jobIds": [r["imageId"] for r in rows]}
        )
        controls = [receipt, anchor]
        if self.daily_limit:
            controls.append(self.quota(owner, now, len(files)))
        try:
            self.db.transact_write_items(TransactItems=[*controls, *map(self.put, rows)])
        except ClientError as error:
            if error.response["Error"]["Code"] != "TransactionCanceledException":
                raise
            # A simultaneous request can have committed after the consistent read.
            winner = self.get(receipt_id)
            if winner:
                return self.replay(winner, owner, fingerprint, now), False
            reasons = error.response.get("CancellationReasons", [])
            failures = {i for i, item in enumerate(reasons) if item.get("Code") == "ConditionalCheckFailed"}
            if self.daily_limit and 2 in failures:
                raise Problem(429, "DAILY_LIMIT") from None
            if batch and 1 in failures:
                raise Problem(409, "BATCH_FULL") from None
            raise
        return rows, True

    def confirm(self, owner, batch, uploaded_ids, failed_ids, now):
        self.owned(owner, "batch:" + batch)
        at = iso(now)
        if uploaded_ids:
            items = [
                {
                    "Update": {
                        "TableName": self.table,
                        "Key": encode({"imageId": identity}),
                        "UpdateExpression": "SET uploadedAt = if_not_exists(uploadedAt, :at)",
                        "ConditionExpression": "ownerId = :owner AND batchId = :batch AND attribute_exists(imageId)",
                        "ExpressionAttributeValues": encode({":at": at, ":owner": owner, ":batch": batch}),
                    }
                }
                for identity in uploaded_ids
            ]
            try:
                self.db.transact_write_items(TransactItems=items)
            except ClientError as error:
                if error.response["Error"]["Code"] != "TransactionCanceledException":
                    raise
                for identity in uploaded_ids:
                    row = self.owned(owner, identity)
                    require(row.get("batchId") == batch, 404, "NOT_FOUND")
                raise
        for identity in failed_ids:
            try:
                self.db.update_item(
                    TableName=self.table,
                    Key=encode({"imageId": identity}),
                    UpdateExpression="SET #s = :failed, failedAt = if_not_exists(failedAt, :at), errorCode = if_not_exists(errorCode, :code)",
                    ConditionExpression="ownerId = :owner AND batchId = :batch AND #s = :pending AND attribute_not_exists(uploadedAt)",
                    ExpressionAttributeNames={"#s": "status"},
                    ExpressionAttributeValues=encode(
                        {
                            ":owner": owner,
                            ":batch": batch,
                            ":pending": "PENDING",
                            ":failed": "UPLOAD_FAILED",
                            ":at": at,
                            ":code": "UPLOAD_FAILED",
                        }
                    ),
                )
            except self.db.exceptions.ConditionalCheckFailedException:
                row = self.owned(owner, identity)
                require(row.get("batchId") == batch, 404, "NOT_FOUND")
                # Allow idempotent replays when the item already failed upload, completed,
                # or moved into processing/uploaded state via another path.
        return self.progress(owner, batch)

    @staticmethod
    def _summarize(rows):
        counts: Counter[str] = Counter()
        uploaded = 0
        queued = 0
        awaiting = 0
        for row in rows:
            st = row["status"]
            counts[st] += 1
            if "uploadedAt" in row or st in ("PROCESSING", "RETRYING", "COMPLETED", "FAILED"):
                uploaded += 1
                if st == "PENDING":
                    queued += 1
            elif st == "PENDING":
                awaiting += 1
        completed = counts["COMPLETED"]
        failed = counts["FAILED"] + counts["UPLOAD_FAILED"] + counts["EXPIRED"]
        processing = counts["PROCESSING"] + counts["RETRYING"]
        return counts, uploaded, awaiting, queued, processing, completed, failed

    def workspace_summary(self, owner):
        pages = self.db.get_paginator("query").paginate(
            TableName=self.table,
            IndexName="owner-created-index",
            KeyConditionExpression="ownerId = :owner",
            ExpressionAttributeValues=encode({":owner": owner}),
            ProjectionExpression="#s, uploadedAt",
            ExpressionAttributeNames={"#s": "status"},
        )
        rows = (decode(item) for page in pages for item in page["Items"])
        counts, uploaded, awaiting, queued, processing, completed, failed = self._summarize(rows)
        total = sum(counts.values())
        return {
            "total": total,
            "uploaded": uploaded,
            "awaitingUpload": awaiting,
            "queued": queued,
            "processing": processing,
            "completed": completed,
            "failed": failed,
            "remaining": max(0, total - completed - failed),
        }

    def gallery(self, owner, route, params, now):
        require(set(params) <= {"limit", "cursor"})
        limit = params.get("limit", "20")
        require(isinstance(limit, str) and re.fullmatch(r"[1-9]|[1-4][0-9]|50", limit))
        options = dict(
            TableName=self.table,
            IndexName="owner-created-index",
            KeyConditionExpression="ownerId = :owner",
            ExpressionAttributeValues=encode({":owner": owner}),
            ScanIndexForward=False,
            Limit=int(limit),
        )
        if "cursor" in params:
            options["ExclusiveStartKey"] = self.cursors.unpack(params["cursor"], owner, route, now)
        if route == "/failures":
            options.update(
                FilterExpression="#s IN (:failed, :upload, :expired)",
                ExpressionAttributeNames={"#s": "status"},
            )
            options["ExpressionAttributeValues"].update(
                encode({":failed": "FAILED", ":upload": "UPLOAD_FAILED", ":expired": "EXPIRED"})
            )
        page = self.db.query(**options)
        items = [public_job(decode(item), now) for item in page["Items"]]
        cursor = None
        if page.get("LastEvaluatedKey"):
            cursor = self.cursors.pack(owner, route, page["LastEvaluatedKey"], now)
        out: dict[str, object] = {"items": items, "nextCursor": cursor}
        if route == "/images" and "cursor" not in params:
            out["workspace"] = self.workspace_summary(owner)
        return out

    def progress(self, owner, batch):
        anchor = self.owned(owner, "batch:" + batch)
        pages = self.db.get_paginator("query").paginate(
            TableName=self.table,
            IndexName="batchId-index",
            KeyConditionExpression="batchId = :batch",
            ExpressionAttributeValues=encode({":batch": batch}),
            ProjectionExpression="ownerId, #s, uploadedAt",
            ExpressionAttributeNames={"#s": "status"},
        )
        rows = (
            row for page in pages for item in page["Items"] if (row := decode(item)).get("ownerId") == owner
        )
        counts, uploaded, awaiting, queued, processing, completed, failed = self._summarize(rows)
        observed = sum(counts.values())
        # A simultaneous append can already be visible in the index.
        total = max(int(anchor["jobCount"]), observed)
        terminal = completed + failed
        not_indexed = total - observed
        return {
            "batchId": batch,
            "total": total,
            "accepted": total,
            "uploaded": uploaded,
            "awaitingUpload": awaiting + not_indexed,
            "queued": queued,
            "processing": processing,
            "completed": completed,
            "failed": failed,
            "remaining": max(0, total - terminal),
            "notIndexed": not_indexed,
            "counts": {k: counts[k] for k in STATUSES},
            "completionPercent": round(100 * terminal / total, 2),
        }

    def manual_retry(self, owner, identity, sqs, queue_url, now):
        row = self.owned(owner, identity)
        require(row.get("status") == "FAILED", 409, "INVALID_RETRY_STATE")
        failure_type = row.get("failureType") or classify_failure(row.get("errorCode"))
        require(failure_type != "PERMANENT", 409, "PERMANENT_FAILURE")
        require(int(row.get("manualRetryCount", 0)) < 3, 429, "RETRY_LIMIT_REACHED")
        require(sqs is not None and bool(queue_url), 503, "SERVICE_UNAVAILABLE")
        at = iso(now)
        try:
            updated = self.db.update_item(
                TableName=self.table,
                Key=encode({"imageId": identity}),
                UpdateExpression=(
                    "SET #s = :retrying, retriedAt = :at ADD manualRetryCount :one "
                    "REMOVE dlqMessageId, dlqArchiveKey, dlqArchivedAt, errorCode, errorStage, failedAt, failureType"
                ),
                ConditionExpression="ownerId = :owner AND #s = :failed AND (attribute_not_exists(manualRetryCount) OR manualRetryCount < :max)",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues=encode(
                    {
                        ":owner": owner,
                        ":failed": "FAILED",
                        ":retrying": "RETRYING",
                        ":at": at,
                        ":one": 1,
                        ":max": 3,
                    }
                ),
                ReturnValues="ALL_NEW",
            )
        except self.db.exceptions.ConditionalCheckFailedException:
            raise Problem(409, "INVALID_RETRY_STATE") from None
        refreshed = decode(updated.get("Attributes", {})) or self.get(identity)
        obj: dict[str, object] = {"key": refreshed["originalKey"]}
        if refreshed.get("originalETag"):
            obj["eTag"] = refreshed["originalETag"]
        if refreshed.get("originalSize") is not None:
            obj["size"] = int(refreshed["originalSize"])
        event = {
            "Records": [
                {
                    "eventSource": "aws:s3",
                    "eventName": "ObjectCreated:ManualRetry",
                    "eventTime": at,
                    "s3": {"bucket": {"name": refreshed["originalBucket"]}, "object": obj},
                }
            ]
        }
        sqs.send_message(QueueUrl=queue_url, MessageBody=json.dumps(event))
        return public_job(refreshed, now)
