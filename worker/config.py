"""Configuration shared by the library and the command-line demo."""

import os
from dataclasses import dataclass, fields

BYTE_LIMIT = 26_214_400
PIXEL_LIMIT = 16_000_000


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
