import json
from io import BytesIO

import pytest
from PIL import Image, ImageDraw, JpegImagePlugin

from worker.config import ImageConfig
from worker.image_processor import ImageValidationError, process_image


def encode(image, fmt="PNG", **options):
    stream = BytesIO()
    image.save(stream, fmt, **options)
    return stream.getvalue()


@pytest.mark.parametrize(
    ("fmt", "size", "expected"),
    [
        ("JPEG", (1200, 800), (300, 200)),
        ("JPEG", (600, 1200), (150, 300)),
        ("JPEG", (900, 900), (300, 300)),
        ("PNG", (640, 480), (300, 225)),
        ("WEBP", (480, 640), (225, 300)),
        ("PNG", (31, 17), (31, 17)),
        ("JPEG", (4000, 3000), (300, 225)),
    ],
    ids=["landscape", "portrait", "square", "png", "webp", "small", "large"],
)
def test_thumbnail_and_metadata(fmt, size, expected):
    source = encode(Image.new("RGB", size, "navy"), fmt)
    result = process_image(source)
    with Image.open(BytesIO(result.thumbnail)) as thumb:
        thumb.load()
        assert thumb.format == "JPEG"
        assert thumb.mode == "RGB"
        assert thumb.size == expected

    metadata = json.loads(json.dumps(result.metadata))
    assert metadata["processingTimeMs"] >= 0
    assert metadata == {
        "originalFormat": fmt,
        "originalSize": len(source),
        "originalWidth": size[0],
        "originalHeight": size[1],
        "thumbnailFormat": "JPEG",
        "thumbnailSize": len(result.thumbnail),
        "thumbnailWidth": expected[0],
        "thumbnailHeight": expected[1],
        "processingTimeMs": metadata["processingTimeMs"],
    }


def test_exif_rotation_and_metadata_removal():
    image = Image.new("RGB", (800, 400), "blue")
    ImageDraw.Draw(image).rectangle((0, 0, 399, 399), fill="red")
    exif = Image.Exif()
    exif[274] = 6  # Rotate 90 degrees clockwise for display.
    exif[315] = "Private artist"
    data = encode(image, "JPEG", exif=exif)
    result = process_image(data)
    assert result.metadata["originalWidth"] == 800
    with Image.open(BytesIO(result.thumbnail)) as output:
        assert output.size == (150, 300)
        top_px = output.getpixel((75, 50))
        bottom_px = output.getpixel((75, 250))
        assert isinstance(top_px, tuple) and top_px[0] > 240
        assert isinstance(bottom_px, tuple) and bottom_px[2] > 240
        assert not output.getexif()


@pytest.mark.parametrize("fmt", ["PNG", "WEBP"])
def test_transparency(fmt):
    image = Image.new("RGBA", (600, 200), (0, 0, 0, 0))
    ImageDraw.Draw(image).rectangle((300, 0, 599, 199), fill=(255, 0, 0, 128))
    output = process_image(encode(image, fmt))
    with Image.open(BytesIO(output.thumbnail)) as thumb:
        assert thumb.getpixel((50, 50)) == pytest.approx((255, 255, 255), abs=4)
        assert thumb.getpixel((250, 50)) == pytest.approx((255, 127, 127), abs=4)


def test_palette_transparency():
    image = Image.new("P", (60, 40), 0)
    image.putpalette([0, 0, 0, 255, 0, 0])
    output = process_image(encode(image, transparency=0))
    with Image.open(BytesIO(output.thumbnail)) as thumb:
        assert thumb.getpixel((20, 20)) == (255, 255, 255)


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_missing_tail(fmt):
    data = encode(Image.new("RGB", (200, 200), "green"), fmt)
    with pytest.raises(ImageValidationError) as error:
        process_image(data[:-2])
    assert error.value.code == "INVALID_IMAGE"


def test_png_checksum():
    data = bytearray(encode(Image.new("RGB", (30, 30))))
    data[-13] ^= 1  # Last byte of the IDAT checksum, just before IEND.
    with pytest.raises(ImageValidationError) as error:
        process_image(bytes(data))
    assert error.value.code == "INVALID_IMAGE"


def test_unsupported_format():
    with pytest.raises(ImageValidationError) as error:
        process_image(encode(Image.new("RGB", (16, 16)), "GIF"))
    assert error.value.code == "UNSUPPORTED_FORMAT"


def test_animated_image():
    data = encode(
        Image.new("RGB", (12, 12)), save_all=True, append_images=[Image.new("RGB", (12, 12), "yellow")]
    )
    with pytest.raises(ImageValidationError) as error:
        process_image(data)
    assert error.value.code == "ANIMATED_IMAGE"


def test_limits_before_decode(monkeypatch):
    data = encode(Image.new("RGB", (60, 50)))
    process_image(data, ImageConfig(max_image_bytes=len(data), max_image_pixels=3000))

    def unexpected_decode(*args, **kwargs):
        pytest.fail("over-limit image reached pixel decoding")

    monkeypatch.setattr(Image.Image, "load", unexpected_decode)
    with pytest.raises(ImageValidationError) as pixels:
        process_image(data, ImageConfig(max_image_pixels=2999))
    assert pixels.value.code == "PIXEL_LIMIT"
    with pytest.raises(ImageValidationError) as size:
        process_image(data, ImageConfig(max_image_bytes=len(data) - 1))
    assert size.value.code == "BYTE_LIMIT"


@pytest.mark.parametrize("limit", [75, 40], ids=["warning", "error"])
def test_pillow_bomb_guard(monkeypatch, limit):
    data = encode(Image.new("RGB", (10, 10)))
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", limit)
    with pytest.raises(ImageValidationError) as error:
        process_image(data)
    assert error.value.code == "PIXEL_LIMIT"


@pytest.mark.parametrize(
    ("mode", "lossless", "chunk"),
    [
        ("RGB", False, b"VP8 "),
        ("RGB", True, b"VP8L"),
        ("RGBA", False, b"VP8X"),
    ],
)
def test_webp_before_open(monkeypatch, mode, lossless, chunk):
    data = encode(Image.new(mode, (41, 23)), "WEBP", lossless=lossless)
    assert data[12:16] == chunk
    process_image(data, ImageConfig(max_image_pixels=41 * 23))

    def unexpected_open(*args, **kwargs):
        pytest.fail("WebP reached the decoder before the canvas limit check")

    monkeypatch.setattr(Image, "open", unexpected_open)
    with pytest.raises(ImageValidationError) as error:
        process_image(data, ImageConfig(max_image_pixels=41 * 23 - 1))
    assert error.value.code == "PIXEL_LIMIT"


def test_environment_overrides(monkeypatch):
    data = encode(Image.new("RGB", (600, 300)))
    monkeypatch.setenv("THUMBNAIL_WIDTH", "160")
    monkeypatch.setenv("THUMBNAIL_HEIGHT", "60")
    monkeypatch.setenv("JPEG_QUALITY", "35")
    monkeypatch.setenv("MAX_IMAGE_PIXELS", "180000")
    monkeypatch.setenv("MAX_IMAGE_BYTES", str(len(data)))
    assert ImageConfig.from_env() == ImageConfig(160, 60, 35, len(data), 180000)
    result = process_image(data)
    with Image.open(BytesIO(result.thumbnail)) as thumb:
        assert thumb.size == (120, 60)
        with Image.open(BytesIO(encode(Image.new("RGB", (8, 8)), "JPEG", quality=35))) as reference:
            assert isinstance(thumb, JpegImagePlugin.JpegImageFile)
            assert isinstance(reference, JpegImagePlugin.JpegImageFile)
            assert thumb.quantization == reference.quantization


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("JPEG_QUALITY", "101"),
        ("THUMBNAIL_WIDTH", "0"),
        ("THUMBNAIL_HEIGHT", "invalid"),
        ("MAX_IMAGE_BYTES", "-1"),
        ("MAX_IMAGE_PIXELS", "0"),
    ],
)
def test_bad_environment(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=name):
        ImageConfig.from_env()


def test_default_byte_boundary():
    config = ImageConfig()
    assert config.max_image_bytes == 25 * 1024 * 1024
    assert config.max_image_pixels == 16_000_000
    # A JPEG followed by padding keeps decoded dimensions constant.
    stream = BytesIO()
    Image.new("RGB", (32, 24)).save(stream, format="JPEG")
    data = stream.getvalue().ljust(config.max_image_bytes, b"\0")
    assert process_image(data, config).metadata["originalSize"] == len(data)
    with pytest.raises(ImageValidationError) as exc:
        process_image(data + b"\0", config)
    assert exc.value.code == "BYTE_LIMIT"
