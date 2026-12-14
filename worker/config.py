"""Configuration shared by the library, worker, API contracts, and CLI demo."""

import os
from dataclasses import dataclass, fields
from decimal import Decimal

from .errors import ImageValidationError

BYTE_LIMIT = 26_214_400
PIXEL_LIMIT = 16_000_000
OUTPUT_FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
OUTPUT_EXTENSIONS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}
RESIZE_MODES = ("contain", "crop")
DEFAULT_MULTI_SIZES = (150, 400, 800)


@dataclass(frozen=True)
class ImageConfig:
    thumbnail_width: int = 300
    thumbnail_height: int = 300
    jpeg_quality: int = 85
    max_image_bytes: int = BYTE_LIMIT
    max_image_pixels: int = PIXEL_LIMIT

    def __post_init__(self) -> None:
        for field in fields(self):
            value = getattr(self, field.name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{field.name.upper()} must be a positive integer")
        if self.jpeg_quality > 100:
            raise ValueError("JPEG_QUALITY must be between 1 and 100")
        if self.max_image_bytes > BYTE_LIMIT or self.max_image_pixels > PIXEL_LIMIT:
            raise ValueError("Image limits cannot exceed 25 MiB or 16 million pixels")

    @classmethod
    def from_env(cls) -> "ImageConfig":
        overrides = {}
        for field in fields(cls):
            name = field.name.upper()
            if name in os.environ:
                try:
                    overrides[field.name] = int(os.environ[name])
                except ValueError as exc:
                    raise ValueError(f"{name} must be an integer") from exc
        return cls(**overrides)


@dataclass(frozen=True)
class TransformSpec:
    formats: tuple[str, ...] = ("JPEG",)
    sizes: tuple[int, ...] = (300,)
    quality: int = 85
    resize_mode: str = "contain"
    strip_metadata: bool = True
    legacy: bool = True

    def __post_init__(self) -> None:
        if not self.formats or len(self.formats) > 3 or any(f not in OUTPUT_FORMATS for f in self.formats):
            raise ImageValidationError("INVALID_TRANSFORM", "Unsupported output format requested.")
        if (
            not self.sizes
            or len(self.sizes) > 4
            or any(type(s) is not int or not 32 <= s <= 2048 for s in self.sizes)
        ):
            raise ImageValidationError("INVALID_TRANSFORM", "Target size must be between 32 and 2048 px.")
        if type(self.quality) is not int or not 1 <= self.quality <= 100:
            raise ImageValidationError("INVALID_TRANSFORM", "Output quality must be between 1 and 100.")
        if self.resize_mode not in RESIZE_MODES:
            raise ImageValidationError("INVALID_TRANSFORM", "Unsupported resize mode.")
        if type(self.strip_metadata) is not bool:
            raise ImageValidationError("INVALID_TRANSFORM", "stripMetadata must be a boolean.")


def _coerce_int(value: object) -> int:
    if type(value) is int:
        return value
    if isinstance(value, Decimal) and value == int(value):
        return int(value)
    return -1


def parse_transform(raw: dict | None, config: ImageConfig) -> TransformSpec:
    """Resolve user-selected transform options while keeping legacy jobs at single 300px JPEG."""
    if not raw:
        edge = max(config.thumbnail_width, config.thumbnail_height)
        return TransformSpec(
            formats=("JPEG",),
            sizes=(edge,),
            quality=config.jpeg_quality,
            resize_mode="contain",
            strip_metadata=True,
            legacy=True,
        )
    if not isinstance(raw, dict):
        raise ImageValidationError("INVALID_TRANSFORM", "Transform options must be an object.")
    raw_formats = raw.get("formats", ["JPEG"])
    if not isinstance(raw_formats, list) or not 1 <= len(raw_formats) <= 3:
        raise ImageValidationError("INVALID_TRANSFORM", "Select between 1 and 3 output formats.")
    formats = tuple(dict.fromkeys(str(f).upper() for f in raw_formats))
    raw_sizes = raw.get("sizes", [300])
    if not isinstance(raw_sizes, list) or not 1 <= len(raw_sizes) <= 4:
        raise ImageValidationError("INVALID_TRANSFORM", "Select between 1 and 4 target sizes.")
    sizes = tuple(sorted({_coerce_int(s) for s in raw_sizes}))
    quality = _coerce_int(raw.get("quality", config.jpeg_quality))
    resize_mode = raw.get("resizeMode", "contain")
    strip_metadata = raw.get("stripMetadata", True)
    return TransformSpec(
        formats=formats,
        sizes=sizes,
        quality=quality,
        resize_mode=resize_mode,
        strip_metadata=strip_metadata,
        legacy=False,
    )
