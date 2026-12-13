"""Atomic reservations and tenant-scoped queries against the worker's jobs table."""

import re
from collections import Counter
from uuid import uuid4

from botocore.exceptions import ClientError

from worker.database import decode, encode
from worker.storage_service import image_id

from .contracts import STATUSES, Problem, digest, iso, public_job, require

MAX_BATCH = 1000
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

    def reserve(self, owner, request_id, files, batch, now):
        receipt_id = "request:" + digest([owner, request_id])
        fingerprint = digest([files, batch])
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
            rows.append(
                {
                    "imageId": identity,
                    "batchId": group,
                    "ownerId": owner,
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
            )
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
                FilterExpression="#s IN (:failed, :upload)", ExpressionAttributeNames={"#s": "status"}
            )
            options["ExpressionAttributeValues"].update(
                encode({":failed": "FAILED", ":upload": "UPLOAD_FAILED"})
            )
        page = self.db.query(**options)
        items = [public_job(decode(item), now) for item in page["Items"]]
        cursor = None
        if page.get("LastEvaluatedKey"):
            cursor = self.cursors.pack(owner, route, page["LastEvaluatedKey"], now)
        return {"items": items, "nextCursor": cursor}

    def progress(self, owner, batch):
        anchor = self.owned(owner, "batch:" + batch)
        counts: Counter[str] = Counter()
        pages = self.db.get_paginator("query").paginate(
            TableName=self.table,
            IndexName="batchId-index",
            KeyConditionExpression="batchId = :batch",
            ExpressionAttributeValues=encode({":batch": batch}),
            ProjectionExpression="ownerId, #s",
            ExpressionAttributeNames={"#s": "status"},
        )
        for page in pages:
            for item in page["Items"]:
                row = decode(item)
                if row.get("ownerId") == owner:
                    counts[row["status"]] += 1
        observed = sum(counts.values())
        # A simultaneous append can already be visible in the index.
        total = max(int(anchor["jobCount"]), observed)
        terminal = sum(counts[k] for k in ("COMPLETED", "FAILED", "EXPIRED", "UPLOAD_FAILED"))
        return {
            "batchId": batch,
            "total": total,
            "notIndexed": total - observed,
            "counts": {k: counts[k] for k in STATUSES},
            "completionPercent": round(100 * terminal / total, 2),
        }
