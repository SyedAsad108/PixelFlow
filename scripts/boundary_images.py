"""Generate valid JPEGs at precise byte boundaries. Local files only."""

from io import BytesIO
from pathlib import Path

from PIL import Image

LIMIT = 26_214_400


def jpeg(size, dimensions=(4000, 4000)):
    stream = BytesIO()
    with Image.new("RGB", dimensions, "#26516f") as source:
        source.save(stream, "JPEG")
    data = stream.getvalue()
    # JPEG comment segments count towards the encoded file. Keep the real end marker last.
    remaining = size - len(data)
    if remaining < 4:
        raise ValueError("Requested size cannot fit the image and a comment")
    output = BytesIO()
    output.write(data[:2])
    while remaining:
        n = min(65537, remaining)
        if 0 < remaining - n < 4:
            n -= 4
        output.write(b"\xff\xfe" + (n - 2).to_bytes(2) + b"x" * (n - 4))
        remaining -= n
    output.write(data[2:])
    return output.getvalue()


if __name__ == "__main__":
    root = Path("artifacts/boundary")
    root.mkdir(parents=True, exist_ok=True)
    for label, size in [("below", LIMIT - 1), ("exact", LIMIT), ("over", LIMIT + 1)]:
        path = root / (label + ".jpg")
        path.write_bytes(jpeg(size))
        print(path, path.stat().st_size)
