"""Untrusted HTTP input and public job projections."""

import base64
import hashlib
import hmac
import json
import re
import unicodedata
from datetime import UTC, datetime

from worker.config import OUTPUT_FORMATS, RESIZE_MODES, ImageConfig
from worker.errors import classify_failure

IMAGE = re.compile(r"[0-9a-f]{64}")
BATCH = re.compile(r"[0-9a-f]{32}")
VARIANT = re.compile(r"(?:jpeg|png|webp)-\d{2,4}")
TYPES = {"image/jpeg": {"jpg", "jpeg"}, "image/png": {"png"}, "image/webp": {"webp"}}
LIMIT = ImageConfig().max_image_bytes
STATUSES = ("PENDING", "PROCESSING", "RETRYING", "COMPLETED", "FAILED", "EXPIRED", "UPLOAD_FAILED")
PUBLIC = frozenset(
    """
imageId batchId filename status attempts createdAt uploadedAt processingStartedAt
completedAt failedAt originalWidth originalHeight originalSize originalFormat
thumbnailSize thumbnailWidth thumbnailHeight thumbnailFormat processingTimeMs
inputBytes outputBytes totalOutputBytes savedBytes transform failureType
manualRetryCount dlqArchivedAt retriedAt
""".split()
)
SAFE_ERRORS = {
    "EMPTY_IMAGE",
    "BYTE_LIMIT",
    "INVALID_IMAGE",
    "UNSUPPORTED_FORMAT",
    "ANIMATED_IMAGE",
    "PIXEL_LIMIT",
    "INVALID_TRANSFORM",
    "RECEIVE_LIMIT",
}


class Problem(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status, self.code = status, code


def require(ok, status=400, code="INVALID_REQUEST"):
    if not ok:
        raise Problem(status, code)


def iso(epoch):
    return datetime.fromtimestamp(epoch, UTC).isoformat(timespec="milliseconds")


def digest(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def actor(event, issuer, audience, now, scope):
    # Only API Gateway's verified JWT context is authoritative. Never decode a
    # caller-supplied Authorization header or accept owner IDs from the body.
    try:
        jwt = event["requestContext"]["authorizer"]["jwt"]
        claims = jwt["claims"]
        sub = claims["sub"]
        aud = claims.get("aud", claims.get("client_id"))
        require(
            claims["iss"] == issuer
            and aud == audience
            and isinstance(sub, str)
            and 0 < len(sub) <= 255
            and int(claims["exp"]) > now,
            401,
            "UNAUTHORIZED",
        )
        scopes = jwt.get("scopes", [])
        require(isinstance(scopes, list) and scope in scopes, 403, "FORBIDDEN")
    except (KeyError, AttributeError, ValueError, TypeError, OverflowError):
        raise Problem(401, "UNAUTHORIZED") from None
    return digest([issuer, sub])


def unique_fields(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def parse_body(event, require_key=True):
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    require(
        headers.get("content-type", "").split(";")[0].strip().lower() == "application/json",
        415,
        "JSON_REQUIRED",
    )
    request_id = headers.get("idempotency-key", "")
    if require_key or request_id:
        require(re.fullmatch(r"[a-zA-Z0-9_-]{16,80}", request_id), 400, "INVALID_IDEMPOTENCY_KEY")
    raw = event.get("body")
    require(isinstance(raw, str) and len(raw) <= 98304, 400, "INVALID_BODY")
    try:
        if event.get("isBase64Encoded"):
            raw = base64.b64decode(raw, validate=True).decode()
        require(len(raw.encode()) <= 65536, 413, "BODY_TOO_LARGE")
        data = json.loads(raw, object_pairs_hook=unique_fields)
    except (ValueError, RecursionError):
        raise Problem(400, "INVALID_JSON") from None
    require(isinstance(data, dict))
    return request_id, data


def validate_transform(data):
    raw = data.get("transform")
    if raw is None:
        return None
    require(isinstance(raw, dict), 400, "INVALID_TRANSFORM")
    require(
        set(raw) <= {"formats", "sizes", "quality", "resizeMode", "stripMetadata"},
        400,
        "INVALID_TRANSFORM",
    )
    formats_raw = raw.get("formats", ["JPEG"])
    require(
        isinstance(formats_raw, list) and 1 <= len(formats_raw) <= 3,
        400,
        "INVALID_TRANSFORM",
    )
    formats = []
    for fmt in formats_raw:
        require(isinstance(fmt, str) and fmt.upper() in OUTPUT_FORMATS, 400, "INVALID_TRANSFORM")
        up = fmt.upper()
        if up not in formats:
            formats.append(up)
    sizes_raw = raw.get("sizes", [300])
    require(isinstance(sizes_raw, list) and 1 <= len(sizes_raw) <= 4, 400, "INVALID_TRANSFORM")
    sizes = []
    for edge in sizes_raw:
        require(type(edge) is int and 32 <= edge <= 2048, 400, "INVALID_TRANSFORM")
        if edge not in sizes:
            sizes.append(edge)
    quality = raw.get("quality", 85)
    require(type(quality) is int and 1 <= quality <= 100, 400, "INVALID_TRANSFORM")
    resize_mode = raw.get("resizeMode", "contain")
    require(isinstance(resize_mode, str) and resize_mode in RESIZE_MODES, 400, "INVALID_TRANSFORM")
    strip_metadata = raw.get("stripMetadata", True)
    require(type(strip_metadata) is bool, 400, "INVALID_TRANSFORM")
    return {
        "formats": formats,
        "sizes": sorted(sizes),
        "quality": quality,
        "resizeMode": resize_mode,
        "stripMetadata": strip_metadata,
    }


def validate_files(data, batch):
    if batch:
        require(set(data) <= {"files", "batchId", "transform"} and "files" in data)
        if "batchId" in data:
            require(isinstance(data["batchId"], str) and BATCH.fullmatch(data["batchId"]))
        files = data["files"]
    else:
        require(
            set(data) <= {"filename", "contentType", "size", "sha256", "transform"}
            and {"filename", "contentType", "size", "sha256"} <= set(data)
        )
        files = [{k: data[k] for k in ("filename", "contentType", "size", "sha256")}]
    require(isinstance(files, list) and 1 <= len(files) <= 50, 400, "INVALID_BATCH_SIZE")
    for item in files:
        require(isinstance(item, dict) and set(item) == {"filename", "contentType", "size", "sha256"})
        name, mime = item["filename"], item["contentType"]
        require(
            isinstance(name, str)
            and 1 <= len(name) <= 180
            and name == name.strip()
            and not name.startswith(".")
            and not any(c in name for c in "/\\:")
            and not any(unicodedata.category(c).startswith("C") for c in name)
            and len(name.encode()) <= 255,
            400,
            "INVALID_FILENAME",
        )
        require(
            isinstance(mime, str)
            and mime in TYPES
            and "." in name
            and name.rsplit(".", 1)[1].lower() in TYPES[mime],
            400,
            "INVALID_MEDIA_TYPE",
        )
        require(type(item["size"]) is int and item["size"] >= 1)
        require(item["size"] <= LIMIT, 413, "BYTE_LIMIT")
        require(isinstance(item["sha256"], str) and IMAGE.fullmatch(item["sha256"]), 400, "INVALID_CHECKSUM")
    return files


def validate_confirm(data):
    require(set(data) <= {"uploadedIds", "failedIds"} and bool(data))
    uploaded = data.get("uploadedIds", [])
    failed = data.get("failedIds", [])
    require(isinstance(uploaded, list) and isinstance(failed, list))
    require(1 <= len(uploaded) + len(failed) <= 50, 400, "INVALID_BATCH_SIZE")
    for seq in (uploaded, failed):
        for item in seq:
            require(isinstance(item, str) and IMAGE.fullmatch(item), 400, "INVALID_REQUEST")
    require(len(set(uploaded)) == len(uploaded) and len(set(failed)) == len(failed))
    require(not (set(uploaded) & set(failed)))
    return uploaded, failed


def public_job(row, now):
    out = {k: v for k, v in row.items() if k in PUBLIC}
    if isinstance(row.get("variants"), dict):
        safe_variants = {}
        for variant_id, info in row["variants"].items():
            if not isinstance(info, dict):
                continue
            safe_variants[variant_id] = {
                k: info[k]
                for k in (
                    "variantId",
                    "format",
                    "contentType",
                    "maxEdge",
                    "width",
                    "height",
                    "size",
                    "sha256",
                )
                if k in info
            }
        if safe_variants:
            out["variants"] = safe_variants
    if row["status"] == "PENDING":
        # The upload might already be in S3 with a delayed notification.
        out["uploadWindowClosed"] = now >= row["uploadUntil"]
    if row["status"] in {"FAILED", "RETRYING", "UPLOAD_FAILED"}:
        code = row.get("errorCode")
        safe_code = code if code in SAFE_ERRORS else "PROCESSING_ERROR"
        out["errorCode"] = safe_code
        out["failureType"] = row.get("failureType") or classify_failure(code)
    return out


class Cursors:
    """Bind a continuation key to one owner and query for fifteen minutes."""

    def __init__(self, key):
        if len(key) < 32:
            raise ValueError("Cursor key must contain at least 32 bytes")
        self.key = key

    def sign(self, owner, route, data):
        return hmac.digest(self.key, f"{owner}:{route}:".encode() + data, "sha256")

    def pack(self, owner, route, key, now):
        # Do not send the owner hash or the DynamoDB attribute map to the client.
        raw = json.dumps(
            [int(now) + 900, key["createdOrder"]["S"], key["imageId"]["S"]], separators=(",", ":")
        ).encode()
        return base64.urlsafe_b64encode(self.sign(owner, route, raw) + raw).decode()

    def unpack(self, token, owner, route, now):
        require(isinstance(token, str) and 0 < len(token) <= 2048, 400, "INVALID_CURSOR")
        try:
            data = base64.b64decode(token, altchars=b"-_", validate=True)
            sig, raw = data[:32], data[32:]
            require(
                base64.urlsafe_b64encode(data).decode() == token
                and hmac.compare_digest(self.sign(owner, route, raw), sig),
                400,
                "INVALID_CURSOR",
            )
            expiry, order, identity = json.loads(raw)
            require(now < expiry, 400, "INVALID_CURSOR")
            return {"ownerId": {"S": owner}, "createdOrder": {"S": order}, "imageId": {"S": identity}}
        except (ValueError, TypeError):
            raise Problem(400, "INVALID_CURSOR") from None
