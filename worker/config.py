"""Configuration shared by the library and the command-line demo."""

import os
from dataclasses import dataclass, fields


@dataclass(frozen=True)
class ImageConfig:
    thumbnail_width: int = 300
    thumbnail_height: int = 300
    jpeg_quality: int = 85
    max_image_bytes: int = 25 * 1024 * 1024
    max_image_pixels: int = 16_000_000

    def __post_init__(self) -> None:
        for field in fields(self):
            value = getattr(self, field.name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{field.name.upper()} must be a positive integer")
        if self.jpeg_quality > 100:
            raise ValueError("JPEG_QUALITY must be between 1 and 100")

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
