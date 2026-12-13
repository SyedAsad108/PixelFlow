import json
import subprocess
import sys
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from worker.image_processor import ImageValidationError, process_image

ROOT = Path(__file__).resolve().parents[2]


def run(*args, expected=0):
    result = subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == expected, result.stderr
    return result


def generate(output, *args):
    run("load-testing/generate_images.py", "--output", output, *args)
    return sorted(output.iterdir())


def test_batch_100(tmp_path):
    files = generate(tmp_path, "--count", "100", "--width", "400", "--height", "320")
    assert len(files) == 100
    shapes = set()
    for path in files:
        data = path.read_bytes()
        result = process_image(data)
        assert path.read_bytes() == data
        with Image.open(path) as source, Image.open(BytesIO(result.thumbnail)) as thumb:
            thumb.load()
            shapes.add((source.format, source.size))
            assert result.metadata["originalFormat"] == source.format
            assert thumb.format == "JPEG"
            assert max(thumb.size) == 300
            assert thumb.width * source.height == thumb.height * source.width
    assert len(shapes) == 9  # Each format appears in all three aspect ratios.


@pytest.mark.parametrize("complexity", ["solid", "textured", "noise"])
def test_seed_and_dimensions(tmp_path, complexity):
    args = (
        "--count",
        "1",
        "--width",
        "42",
        "--height",
        "89",
        "--layout",
        "fixed",
        "--formats",
        "png",
        "--complexity",
        complexity,
    )
    first, second, other = [
        generate(tmp_path / name, *args, "--seed", seed)[0]
        for name, seed in [("a", "7"), ("b", "7"), ("c", "8")]
    ]
    assert first.read_bytes() == second.read_bytes()
    assert first.read_bytes() != other.read_bytes()
    with Image.open(first) as image:
        assert image.format == "PNG"
        assert image.size == (42, 89)


def test_corrupt_dataset(tmp_path):
    run("load-testing/generate_corrupted.py", "--output", tmp_path)
    expected = {
        "empty.png": "EMPTY_IMAGE",
        "random.jpg": "INVALID_IMAGE",
        "text.jpg": "INVALID_IMAGE",
        "truncated.jpg": "INVALID_IMAGE",
        "invalid-header.png": "INVALID_IMAGE",
    }
    assert {file.name for file in tmp_path.iterdir()} == expected.keys()
    for name, code in expected.items():
        with pytest.raises(ImageValidationError) as error:
            process_image((tmp_path / name).read_bytes())
        assert error.value.code == code, name


def test_cli_uses_content_and_preserves_files(tmp_path):
    source = tmp_path / "original.jpg"
    Image.new("RGB", (640, 480)).save(source, "PNG")
    before = source.read_bytes()
    target = tmp_path / "output" / "small.jpg"
    result = run("-m", "worker", source, target)
    assert json.loads(result.stdout)["originalFormat"] == "PNG"
    with Image.open(target) as output:
        assert output.size == (300, 225)
        assert output.format == "JPEG"
    run("-m", "worker", source, source, expected=2)
    assert source.read_bytes() == before


def test_cli_rejection(tmp_path):
    source, target = tmp_path / "text.jpg", tmp_path / "bad.jpg"
    source.write_bytes(b"plain text")
    result = run("-m", "worker", source, target, expected=1)
    assert json.loads(result.stderr)["error"] == "INVALID_IMAGE"
    assert not target.exists()


def test_generator_guards(tmp_path):
    script = "load-testing/generate_images.py"
    run(script, "--output", tmp_path, "--count", "0", expected=2)
    run(script, "--output", tmp_path, "--width", "5000", "--height", "5000", expected=2)
    existing = tmp_path / "image-00001.jpg"
    existing.write_bytes(b"existing file")
    run(script, "--output", tmp_path, expected=2)
    assert existing.read_bytes() == b"existing file"
