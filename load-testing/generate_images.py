"""Generate a deterministic local dataset, one file at a time."""

import argparse
import random
from pathlib import Path

from PIL import Image, ImageDraw

EXTENSIONS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}


def make_image(size: tuple[int, int], complexity: str, rng: random.Random) -> Image.Image:
    width, height = size
    if complexity == "solid":
        return Image.new("RGB", size, tuple(rng.randbytes(3)))

    noise = Image.frombytes("RGB", size, rng.randbytes(width * height * 3))
    if complexity == "noise":
        return noise

    # Combine smooth color fields, sharp edges and fine texture for resize tests.
    base = Image.frombytes("RGB", (8, 8), rng.randbytes(8 * 8 * 3))
    base = base.resize(size, Image.Resampling.BICUBIC)
    draw = ImageDraw.Draw(base)
    for _ in range(12):
        x, y = rng.randrange(width), rng.randrange(height)
        radius = rng.randint(1, max(1, min(size) // 6))
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), tuple(rng.randbytes(3)))
    return Image.blend(base, noise, 0.12)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("samples/valid"))
    parser.add_argument("--count", type=int, default=9)
    parser.add_argument("--width", type=int, default=800)
    parser.add_argument("--height", type=int, default=600)
    parser.add_argument("--layout", choices=("mixed", "fixed"), default="mixed")
    parser.add_argument("--formats", nargs="+", type=str.upper, choices=EXTENSIONS,
                        default=list(EXTENSIONS))
    parser.add_argument("--complexity", choices=("solid", "textured", "noise"), default="textured")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if min(args.count, args.width, args.height) <= 0:
        parser.error("count, width and height must be positive")
    if args.width * args.height > 16_000_000:
        parser.error("use at most 16 million pixels per generated image")
    if max(args.width, args.height) > 16_383:
        parser.error("use sides of at most 16383 pixels for WebP compatibility")

    rng = random.Random(args.seed)
    short, long = sorted((args.width, args.height))
    sizes = [(long, short), (short, long), (short, short)]
    args.output.mkdir(parents=True, exist_ok=True)
    for index in range(args.count):
        size = sizes[index % 3] if args.layout == "mixed" else (args.width, args.height)
        # Rotate formats every three files so each format sees all three shapes.
        offset = index // 3 if len(args.formats) % 3 == 0 else 0
        fmt = args.formats[(index + offset) % len(args.formats)]
        path = args.output / f"image-{index + 1:05d}.{EXTENSIONS[fmt]}"
        if path.exists():
            parser.error(f"{path} already exists, choose a new --output directory")
        with make_image(size, args.complexity, rng) as image, path.open("xb") as stream:
            image.save(stream, format=fmt)
    print(f"Created {args.count} valid images in {args.output} (seed {args.seed})")


if __name__ == "__main__":
    main()
