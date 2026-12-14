"""Offline static secret & Terraform security-posture gate for PixelFlow CI."""

from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("AWS_ACCESS_KEY_ID", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("PRIVATE_KEY_BLOCK", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----")),
    ("GITHUB_PAT", re.compile(r"\b(?:ghp|gho|ghu|ghs)_[A-Za-z0-9]{30,}\b")),
]

TEXT_SUFFIXES = {
    ".py",
    ".ts",
    ".tsx",
    ".js",
    ".json",
    ".yaml",
    ".yml",
    ".tf",
    ".tfvars",
    ".hcl",
    ".ps1",
    ".sh",
    ".md",
    ".html",
    ".css",
}

SKIP_DIRS = {".git", "node_modules", ".venv", "dist", "artifacts", "terraform-data"}


def scan_repository(root: pathlib.Path = ROOT) -> list[str]:
    """Scan tracked source/config files for secret leaks and critical IaC regressions."""
    findings: list[str] = []
    for path in sorted(root.rglob("*")):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        for label, pattern in SECRET_PATTERNS:
            if pattern.search(text):
                findings.append(f"{rel}: matched {label}")

    tf_text = "\n".join(p.read_text(encoding="utf-8") for p in sorted((root / "terraform").glob("*.tf")))
    for required_guard, desc in (
        ("DenyInsecureTransport", "Missing TLS deny policy in terraform/"),
        ("block_public_acls", "Missing S3 PublicAccessBlock in terraform/"),
        ("enforce_https|aws:SecureTransport", "Missing SecureTransport condition in terraform/"),
        (
            r"readonlyRootFilesystem|readonly_root_filesystem",
            "Missing read-only root filesystem in ECS task definition",
        ),
        (r'drop\s*=\s*\["ALL"\]', "Missing Linux capability drop in ECS task definition"),
    ):
        if not re.search(required_guard, tf_text):
            findings.append(f"terraform/: {desc}")

    s3_file = root / "terraform" / "s3.tf"
    if s3_file.exists():
        s3_body = s3_file.read_text(encoding="utf-8")
        if "public-read" in s3_body:
            findings.append("terraform/s3.tf: forbids public-read ACL on media buckets")

    return findings


def main() -> int:
    findings = scan_repository()
    if findings:
        for item in findings:
            print(f"SECURITY FAILURE: {item}", file=sys.stderr)
        return 1
    print("Security static gate passed: 0 secret leaks, core Terraform controls intact.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
