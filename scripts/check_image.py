"""Build, inspect and scan a single-platform worker. Requires Docker, never AWS."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections import Counter
from pathlib import Path

TRIVY = "aquasec/trivy@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36"
PROBE = """
import os
from worker.health import Liveness, check
from worker.config import ImageConfig
assert os.getuid() == os.getgid() == 10001
config = ImageConfig.from_env()
assert (config.max_image_bytes, config.max_image_pixels) == (26214400, 16000000)
h = Liveness()
h.start()
assert check()
h.last -= 181
assert not check()
h.tick()
assert check()
"""


def report(message):
    print(message, flush=True)
    if "GITHUB_STEP_SUMMARY" in os.environ:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf8") as out:
            print(message, file=out)


def inspect_image(tag, sha):
    image = json.loads(subprocess.check_output(["docker", "image", "inspect", tag]))[0]
    config = image["Config"]
    if not (
        image["Os"] == "linux"
        and image["Architecture"] == "amd64"
        and config["User"] == "10001:10001"
        and config["Entrypoint"] == ["python", "-m", "worker.worker"]
        and config["Labels"]["org.opencontainers.image.revision"] == sha
        and config["StopSignal"] == "SIGTERM"
    ):
        raise ValueError("Worker image identity or configuration mismatch")
    # The containerd store can report a manifest ID where classic Docker reports the config ID.
    return (image.get("Descriptor") or {}).get("annotations", {}).get("config.digest", image["Id"])


def check(sha, export=None, sbom=None):
    if not re.fullmatch("[a-f0-9]{40}", sha):
        raise ValueError("Full commit SHA required")
    tag = "pixelflow-worker:" + sha
    subprocess.run(
        [
            "docker",
            "build",
            "--platform",
            "linux/amd64",
            "--provenance=false",
            "--build-arg",
            "REVISION=" + sha,
            "-t",
            tag,
            "worker",
        ],
        check=True,
    )
    digest = inspect_image(tag, sha)
    report(f"Worker build for `{sha}` · image configuration digest `{digest}`")
    subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "--cap-drop=ALL",
            "-e",
            "MAX_IMAGE_BYTES=26214400",
            "-e",
            "MAX_IMAGE_PIXELS=16000000",
            "--entrypoint",
            "python",
            tag,
            "-c",
            PROBE,
        ],
        check=True,
    )
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "image.tar"
        subprocess.run(["docker", "save", "-o", str(archive), tag], check=True)
        with tarfile.open(archive) as tar:
            mf = tar.extractfile("manifest.json")
            assert mf is not None
            (record,) = json.load(mf)
            cfg_entry = tar.extractfile(record["Config"])
            assert cfg_entry is not None
            config = cfg_entry.read()
            if digest != "sha256:" + hashlib.sha256(config).hexdigest():
                raise ValueError("Saved configuration does not match Docker inspection")
        result = subprocess.check_output(
            [
                "docker",
                "run",
                "--rm",
                "-v",
                "pixelflow-trivy-cache:/root/.cache",
                "-v",
                f"{tmp}:/scan:ro",
                TRIVY,
                "image",
                "--input",
                "/scan/image.tar",
                "--no-progress",
                "--scanners",
                "vuln",
                "--format",
                "json",
            ]
        )
        rows = json.loads(result)["Results"]
        if not {"os-pkgs", "lang-pkgs"} <= {row["Class"] for row in rows}:
            raise RuntimeError("Missing OS or package scan coverage")
        findings = [v for row in rows for v in row.get("Vulnerabilities", [])]
        counts = Counter(v["Severity"] for v in findings)
        report(
            "Trivy · "
            + " · ".join(f"{k} {counts[k]}" for k in ("CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN"))
        )
        for v in findings:
            if v["Severity"] in ("HIGH", "CRITICAL"):
                print(v["VulnerabilityID"], v["PkgName"], v.get("FixedVersion", "no fix"))
        if counts["HIGH"] + counts["CRITICAL"]:
            raise RuntimeError("Image blocked by vulnerability threshold")
        sbom_target = sbom or os.environ.get("SBOM_OUTPUT")
        sbom_hash = ""
        if sbom_target:
            sbom_file = Path(tmp) / "sbom.cdx.json"
            subprocess.run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "-v",
                    "pixelflow-trivy-cache:/root/.cache",
                    "-v",
                    f"{tmp}:/scan",
                    TRIVY,
                    "image",
                    "--input",
                    "/scan/image.tar",
                    "--no-progress",
                    "--format",
                    "cyclonedx",
                    "--output",
                    "/scan/sbom.cdx.json",
                ],
                check=True,
            )
            shutil.copyfile(sbom_file, sbom_target)
            with open(sbom_target, "rb") as sf:
                sbom_hash = hashlib.file_digest(sf, "sha256").hexdigest()
            report(f"CycloneDX SBOM generated · sha256 `{sbom_hash}`")
        if export is not None:
            # Transfer the exact scanned bytes to a fresh runner. Never rebuild under OIDC.
            shutil.copyfile(archive, export)
            with open(export, "rb") as image:
                archive_hash = hashlib.file_digest(image, "sha256").hexdigest()
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as out:
            print("config_digest=" + digest, file=out)
            if export is not None:
                print("archive_hash=" + archive_hash, file=out)
            if sbom_hash:
                print("sbom_hash=" + sbom_hash, file=out)


if __name__ == "__main__":
    check(*sys.argv[1:])
