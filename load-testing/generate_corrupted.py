"""Create five repeatable negative test cases without damaging real files."""

import argparse
import random
from io import BytesIO
from pathlib import Path

from PIL import Image


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("samples/corrupt"))
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    rng = random.Random(args.seed)
    jpeg = BytesIO()
    with Image.frombytes("RGB", (128, 96), rng.randbytes(128 * 96 * 3)) as image:
        image.save(jpeg, "JPEG")
    data = jpeg.getvalue()
    cases = {
        "random.jpg": rng.randbytes(1024),
        "empty.png": b"",
        "truncated.jpg": data[: len(data) // 2],
        "text.jpg": b"This is plain text, even with a .jpg extension.\n",
        "invalid-header.png": b"\x89PNG\r\n\x1a\nBAD_HEADER",
    }
    args.output.mkdir(parents=True, exist_ok=True)
    for name, content in cases.items():
        path = args.output / name
        if path.exists():
            parser.error(f"{path} already exists, choose a new --output directory")
        with path.open("xb") as stream:
            stream.write(content)
    print(f"Created {len(cases)} invalid files in {args.output} (seed {args.seed})")


if __name__ == "__main__":
    main()
