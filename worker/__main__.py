"""Local demo: python -m worker INPUT OUTPUT.jpg"""

import argparse
import json
import sys
from pathlib import Path

from .config import ImageConfig
from .image_processor import ImageValidationError, process_image


def main() -> int:
    parser = argparse.ArgumentParser(description="Create one PixelFlow JPEG thumbnail.")
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path, help="New JPEG file, never overwritten")
    args = parser.parse_args()
    try:
        config = ImageConfig.from_env()
        with args.source.open("rb") as source:
            data = source.read(config.max_image_bytes + 1)
        result = process_image(data, config)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("xb") as output:
            output.write(result.thumbnail)
    except ImageValidationError as exc:
        print(json.dumps({"error": exc.code, "message": str(exc)}), file=sys.stderr)
        return 1
    except (ValueError, OSError) as exc:
        print(json.dumps({"error": "LOCAL_ERROR", "message": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result.metadata, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
