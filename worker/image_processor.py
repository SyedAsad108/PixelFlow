"""Convert untrusted image bytes into bounded JPEG/PNG/WebP variants and JSON-ready metadata."""

import struct
import warnings
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from time import perf_counter_ns
from typing import Any

from PIL import Image, ImageOps, UnidentifiedImageError

from .config import (
    OUTPUT_EXTENSIONS,
    OUTPUT_FORMATS,
    ImageConfig,
    TransformSpec,
    parse_transform,
)
from .errors import ImageValidationError

SUPPORTED = ("JPEG", "PNG", "WEBP")


@dataclass(frozen=True)
class VariantArtifact:
    variant_id: str
    format: str
    content_type: str
    extension: str
    max_edge: int
    width: int
    height: int
    bytes_data: bytes
    sha256: str


@dataclass(frozen=True)
class ImageResult:
    thumbnail: bytes
    metadata: dict[str, Any]
    variants: tuple[VariantArtifact, ...] = ()


def _check_dimensions(width: int, height: int, limit: int) -> None:
    if width < 1 or height < 1 or width * height > limit:
        raise ImageValidationError("PIXEL_LIMIT", "Image dimensions exceed the pixel limit.")


def _check_webp_header(data: bytes, limit: int) -> None:
    """WebP can allocate its canvas during Image.open, before Image.load."""
    if not data.startswith(b"RIFF") or data[8:12] != b"WEBP":
        return
    chunk = data[12:16]
    if chunk == b"VP8X" and len(data) >= 30:  # Extended canvas, 24 bits per side.
        width = int.from_bytes(data[24:27], "little") + 1
        height = int.from_bytes(data[27:30], "little") + 1
    elif chunk == b"VP8L" and len(data) >= 25:  # Lossless, two packed 14-bit fields.
        packed = int.from_bytes(data[21:25], "little")
        width = (packed & 0x3FFF) + 1
        height = ((packed >> 14) & 0x3FFF) + 1
    elif chunk == b"VP8 " and len(data) >= 30:  # Lossy, ignore the two scale bits.
        width = int.from_bytes(data[26:28], "little") & 0x3FFF
        height = int.from_bytes(data[28:30], "little") & 0x3FFF
    else:
        raise ImageValidationError("INVALID_IMAGE", "Invalid WebP header.")
    _check_dimensions(width, height, limit)


def _inspect(data: bytes, config: ImageConfig) -> tuple[str, int, int]:
    _check_webp_header(data, config.max_image_pixels)
    # Restrict decoder selection. Recognize common unsupported files separately.
    with Image.open(BytesIO(data), formats=(*SUPPORTED, "GIF", "BMP", "TIFF")) as image:
        if image.format not in SUPPORTED:
            raise ImageValidationError("UNSUPPORTED_FORMAT", "Use JPEG, PNG or WebP.")
        width, height = image.size
        _check_dimensions(width, height, config.max_image_pixels)
        if getattr(image, "is_animated", False):
            raise ImageValidationError("ANIMATED_IMAGE", "Only still images are supported.")
        if image.format == "PNG" and not data.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82"):
            raise ImageValidationError("INVALID_IMAGE", "Missing or damaged PNG end chunk.")
        image_format = image.format
        image.verify()  # Checks for structural damage, including PNG chunk checksums.
        return image_format, width, height


def _prepare_source(
    image: Image.Image, strip_metadata: bool
) -> tuple[Image.Image, bytes | None, bytes | None]:
    image.load()  # Force a full decode. A readable header alone is insufficient.
    ImageOps.exif_transpose(image, in_place=True)
    exif = None if strip_metadata else image.info.get("exif")
    icc = None if strip_metadata else image.info.get("icc_profile")
    if image.has_transparency_data:
        # Expand palette and color-key transparency before filtering the pixels.
        image = image.convert("RGBA")
    elif image.mode != "RGB":
        image = image.convert("RGB")
    return image, exif if isinstance(exif, bytes) else None, icc if isinstance(icc, bytes) else None


def _render_variant(
    source: Image.Image,
    target_edge: int,
    out_format: str,
    quality: int,
    resize_mode: str,
    strip_metadata: bool,
    exif: bytes | None = None,
    icc: bytes | None = None,
    box: tuple[int, int] | None = None,
) -> VariantArtifact:
    target_box = box or (target_edge, target_edge)
    if resize_mode == "crop":
        working = ImageOps.fit(source, target_box, method=Image.Resampling.LANCZOS)
    else:
        working = source.copy()
        working.thumbnail(target_box, Image.Resampling.LANCZOS)
    if working.mode == "RGBA" and out_format == "JPEG":
        background = Image.new("RGB", working.size, "white")
        background.paste(working, mask=working.getchannel("A"))
        working = background
    output = BytesIO()
    if strip_metadata:
        working.info.clear()  # Do not propagate source metadata to public-facing derivatives.
    save_kwargs: dict[str, Any] = {}
    if out_format == "JPEG":
        save_kwargs.update(quality=quality, optimize=True)
    elif out_format == "PNG":
        save_kwargs.update(optimize=True)
    elif out_format == "WEBP":
        save_kwargs.update(quality=quality, method=4)
    if not strip_metadata:
        if exif and out_format in {"JPEG", "WEBP"}:
            save_kwargs["exif"] = exif
        if icc:
            save_kwargs["icc_profile"] = icc
    working.save(output, format=out_format, **save_kwargs)
    raw = output.getvalue()
    variant_id = f"{out_format.lower()}-{target_edge}"
    return VariantArtifact(
        variant_id=variant_id,
        format=out_format,
        content_type=OUTPUT_FORMATS[out_format],
        extension=OUTPUT_EXTENSIONS[out_format],
        max_edge=target_edge,
        width=working.size[0],
        height=working.size[1],
        bytes_data=raw,
        sha256=sha256(raw).hexdigest(),
    )


def _render(image: Image.Image, config: ImageConfig) -> tuple[bytes, tuple[int, int]]:
    source, _, _ = _prepare_source(image, strip_metadata=True)
    edge = max(config.thumbnail_width, config.thumbnail_height)
    artifact = _render_variant(
        source,
        edge,
        "JPEG",
        config.jpeg_quality,
        "contain",
        strip_metadata=True,
        box=(config.thumbnail_width, config.thumbnail_height),
    )
    return artifact.bytes_data, (artifact.width, artifact.height)


def process_image(
    data: bytes,
    config: ImageConfig | None = None,
    transform: TransformSpec | dict[str, Any] | None = None,
) -> ImageResult:
    """Process one still image without modifying the original or doing file I/O."""
    start = perf_counter_ns()
    if config is None:
        config = ImageConfig.from_env()
    spec = transform if isinstance(transform, TransformSpec) else parse_transform(transform, config)
    if not data:
        raise ImageValidationError("EMPTY_IMAGE", "The image is empty.")
    if len(data) > config.max_image_bytes:
        raise ImageValidationError("BYTE_LIMIT", "File exceeds the configured byte limit.")

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image_format, width, height = _inspect(data, config)
            # Pillow requires reopening a verified file before loading its pixels.
            with Image.open(BytesIO(data), formats=(image_format,)) as image:
                source, exif, icc = _prepare_source(image, spec.strip_metadata)
                legacy_box = (config.thumbnail_width, config.thumbnail_height) if spec.legacy else None
                variants = tuple(
                    _render_variant(
                        source,
                        size,
                        fmt,
                        spec.quality,
                        spec.resize_mode,
                        spec.strip_metadata,
                        exif=exif,
                        icc=icc,
                        box=legacy_box,
                    )
                    for size in spec.sizes
                    for fmt in spec.formats
                )
    except ImageValidationError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ImageValidationError("PIXEL_LIMIT", "Pillow rejected unsafe dimensions.") from exc
    except UnidentifiedImageError as exc:
        raise ImageValidationError("INVALID_IMAGE", "Unrecognized or damaged image.") from exc
    except (OSError, SyntaxError, ValueError, EOFError, struct.error, OverflowError) as exc:
        raise ImageValidationError("INVALID_IMAGE", "Image is corrupt or incomplete.") from exc

    primary = next((v for v in variants if v.format == "JPEG" and v.max_edge == 300), variants[0])
    total_output_bytes = sum(len(v.bytes_data) for v in variants)
    saved_bytes = max(0, len(data) - len(primary.bytes_data))
    metadata: dict[str, Any] = {
        "originalFormat": image_format,
        "originalWidth": width,
        "originalHeight": height,
        "originalSize": len(data),
        "thumbnailFormat": primary.format,
        "thumbnailWidth": primary.width,
        "thumbnailHeight": primary.height,
        "thumbnailSize": len(primary.bytes_data),
        "processingTimeMs": (perf_counter_ns() - start) // 1_000_000,
    }
    if not spec.legacy:
        metadata.update(
            inputBytes=len(data),
            outputBytes=len(primary.bytes_data),
            totalOutputBytes=total_output_bytes,
            savedBytes=saved_bytes,
        )
    return ImageResult(primary.bytes_data, metadata, variants)
