"""Convert untrusted image bytes to one bounded JPEG and JSON-ready metadata."""

import struct
import warnings
from dataclasses import dataclass
from io import BytesIO
from time import perf_counter_ns

from PIL import Image, ImageOps, UnidentifiedImageError

from .config import ImageConfig
from .errors import ImageValidationError

SUPPORTED = ("JPEG", "PNG", "WEBP")


@dataclass(frozen=True)
class ImageResult:
    thumbnail: bytes
    metadata: dict[str, int | str]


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


def _render(image: Image.Image, config: ImageConfig) -> tuple[bytes, tuple[int, int]]:
    image.load()  # Force a full decode. A readable header alone is insufficient.
    ImageOps.exif_transpose(image, in_place=True)
    if image.has_transparency_data:
        # Expand palette and color-key transparency before filtering the pixels.
        image = image.convert("RGBA")
    elif image.mode != "RGB":
        image = image.convert("RGB")
    image.thumbnail((config.thumbnail_width, config.thumbnail_height), Image.Resampling.LANCZOS)
    if image.mode == "RGBA":
        background = Image.new("RGB", image.size, "white")
        background.paste(image, mask=image.getchannel("A"))
        image = background

    output = BytesIO()
    image.info.clear()  # Do not propagate source metadata to the public-facing derivative.
    image.save(output, format="JPEG", quality=config.jpeg_quality)
    return output.getvalue(), image.size


def process_image(data: bytes, config: ImageConfig | None = None) -> ImageResult:
    """Process one still image without modifying the original or doing file I/O."""
    start = perf_counter_ns()
    if config is None:
        config = ImageConfig.from_env()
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
                thumbnail, (out_width, out_height) = _render(image, config)
    except ImageValidationError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ImageValidationError("PIXEL_LIMIT", "Pillow rejected unsafe dimensions.") from exc
    except UnidentifiedImageError as exc:
        raise ImageValidationError("INVALID_IMAGE", "Unrecognized or damaged image.") from exc
    except (OSError, SyntaxError, ValueError, EOFError, struct.error, OverflowError) as exc:
        raise ImageValidationError("INVALID_IMAGE", "Image is corrupt or incomplete.") from exc

    return ImageResult(
        thumbnail,
        {
            "originalFormat": image_format,
            "originalWidth": width,
            "originalHeight": height,
            "originalSize": len(data),
            "thumbnailFormat": "JPEG",
            "thumbnailWidth": out_width,
            "thumbnailHeight": out_height,
            "thumbnailSize": len(thumbnail),
            "processingTimeMs": (perf_counter_ns() - start) // 1_000_000,
        },
    )
