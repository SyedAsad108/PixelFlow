"""Create a deterministic Python 3.12 Lambda ZIP from the pinned SDK and an explicit source list."""

import hashlib
import importlib.metadata as md
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "artifacts" / "api.zip"
SOURCE = [
    *sorted((ROOT / "backend").glob("*.py")),
    *(
        ROOT / "worker" / name
        for name in (
            "__init__.py",
            "config.py",
            "errors.py",
            "database.py",
            "queue_service.py",
            "storage_service.py",
        )
    ),
]
PACKAGES = ["boto3", "botocore", "jmespath", "s3transfer", "python-dateutil", "six", "urllib3"]


def package():
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError("Use the Python 3.12 project environment")
    pin = (ROOT / "backend/requirements.txt").read_text().strip()
    if pin != f"boto3=={md.version('boto3')}":
        raise RuntimeError("Install the pinned backend SDK first")
    entries = {p.relative_to(ROOT).as_posix(): p for p in SOURCE}
    for name in PACKAGES:
        dist = md.distribution(name)
        print(name, dist.version)
        for part in dist.files or ():
            if ".." in part.parts or part.suffix in {".pyc", ".exe"}:
                continue
            if part.suffix in {".so", ".pyd", ".dll"} or part.is_absolute():
                raise ValueError("Package is not portable")
            entries[part.as_posix()] = Path(str(dist.locate_file(part)))
    OUTPUT.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(OUTPUT, "w") as archive:
        for name, path in sorted(entries.items()):
            info = zipfile.ZipInfo(name)
            info.external_attr = 0o100644 << 16
            archive.writestr(info, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(OUTPUT) as archive:
        archive.extractall(tmp)
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-S",
                "-c",
                "import sys; sys.path.insert(0,sys.argv[1]); from backend.api import "
                "handler, ROUTES; from backend.observer import handler as obs; "
                "assert callable(handler) and callable(obs) and len(ROUTES)==13",
                tmp,
            ],
            check=True,
        )
    print(
        "Packaged imports OK. Bytes",
        OUTPUT.stat().st_size,
        "SHA256",
        hashlib.sha256(OUTPUT.read_bytes()).hexdigest(),
    )


if __name__ == "__main__":
    package()
