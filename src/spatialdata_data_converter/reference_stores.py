"""Publish spatialdata's reference stores to S3, as a mirror of the committed folder.

spatialdata commits its reference stores in `tests/data/reference_stores/`, with a manifest,
`manifest.json`, listing every file to publish with its sha256. This module uploads exactly those
files, byte for byte, to `s3://<bucket>/<prefix>/<same relative path>`:

- a file already published with the same sha256 is skipped;
- zips and `requirements.txt` files are write-once: if one is published with another sha256, the
  upload stops before uploading anything (a published store must never change; see spatialdata's
  `tests/data/reference_stores/README.md`);
- the other files (`README.md`, `LICENSE`, descriptions) are replaced when they differ;
- `manifest.json` goes last, so it never lists a file that isn't published yet.

It only reads files and runs no spatialdata code, so it can run as the user holding the S3 key.
Kept free of `config` (which sources envvars.sh on import) and of boto3, so it can be unit-tested
with a fake client.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

from spatialdata_data_converter.s3_publish import _is_missing

MANIFEST = "manifest.json"
CONTENT_TYPES = {
    ".zip": "application/zip",
    ".json": "application/json",
    ".md": "text/markdown; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}


class PublishRefused(Exception):
    """Publishing would replace a write-once file, or the local folder is inconsistent."""


def is_write_once(path: str) -> bool:
    """Zips and `requirements.txt` files are never replaced once published."""
    name = path.rsplit("/", 1)[-1]
    return name.endswith(".zip") or name == "requirements.txt"


def content_type(path: str) -> str:
    """Content type to serve `path` with (`LICENSE` and unknown suffixes as plain text)."""
    return CONTENT_TYPES.get(Path(path).suffix, "text/plain; charset=utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_local(folder: Path) -> tuple[bytes, dict[str, bytes]]:
    """Read `manifest.json` and every file it lists; check each file against its sha256.

    Returns the bytes of `manifest.json` and of each listed file, by relative path.
    """
    manifest_path = folder / MANIFEST
    if not manifest_path.is_file():
        raise PublishRefused(f"{manifest_path} does not exist: is this spatialdata's tests/data/reference_stores?")
    manifest_bytes = manifest_path.read_bytes()
    files: dict[str, dict] = json.loads(manifest_bytes)["files"]
    contents: dict[str, bytes] = {}
    mismatches = []
    for relative, entry in files.items():
        path = folder / relative
        if relative.startswith("/") or ".." in Path(relative).parts or not path.is_file():
            mismatches.append(f"{relative}: listed in {MANIFEST} but missing")
            continue
        data = path.read_bytes()
        if sha256_hex(data) != entry["sha256"]:
            mismatches.append(f"{relative}: sha256 {sha256_hex(data)}, {MANIFEST} says {entry['sha256']}")
        contents[relative] = data
    if mismatches:
        raise PublishRefused(f"the local folder doesn't match its {MANIFEST}:\n  " + "\n  ".join(mismatches))
    return manifest_bytes, contents


def remote_sha256(s3, bucket: str, key: str) -> str | None:
    """sha256 of the object at `key`, or None if there is none. Downloads it: the files are small."""
    try:
        body = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    except Exception as e:  # botocore.exceptions.ClientError; not imported to keep this boto3-free
        if _is_missing(e):
            return None
        raise
    return sha256_hex(body)


@dataclass
class Plan:
    """What publishing would do, per relative path."""

    upload: list[str] = field(default_factory=list)
    skip: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)


def plan(s3, bucket: str, prefix: str, manifest_bytes: bytes, contents: dict[str, bytes]) -> Plan:
    """Compare the local files (and `manifest.json`, last) with what is published."""
    result = Plan()
    for relative, data in [*sorted(contents.items()), (MANIFEST, manifest_bytes)]:
        remote = remote_sha256(s3, bucket, f"{prefix}/{relative}")
        local = sha256_hex(data)
        if remote == local:
            result.skip.append(relative)
        elif remote is not None and is_write_once(relative):
            result.conflicts.append(f"{relative}: published with sha256 {remote}, committed {local}")
        else:
            result.upload.append(relative)
    return result


def publish_reference_stores(s3, bucket: str, prefix: str, folder: Path, dry_run: bool = False) -> Plan:
    """Publish the files `folder/manifest.json` lists to `s3://bucket/prefix/`. Returns the plan.

    Raises `PublishRefused` before uploading anything if the folder doesn't match its manifest, or if
    a write-once file is published with other bytes.
    """
    prefix = prefix.strip("/")
    manifest_bytes, contents = read_local(folder)
    result = plan(s3, bucket, prefix, manifest_bytes, contents)
    if result.conflicts:
        raise PublishRefused(
            "published write-once files differ from the committed ones; nothing was uploaded:\n  "
            + "\n  ".join(result.conflicts)
        )
    for relative in result.skip:
        print(f"unchanged {relative}")
    for relative in result.upload:  # manifest.json is last in the plan
        key = f"{prefix}/{relative}"
        if dry_run:
            print(f"would upload {relative} -> s3://{bucket}/{key}")
            continue
        print(f"uploading {relative} -> s3://{bucket}/{key}")
        s3.put_object(
            Bucket=bucket,
            Key=key,
            Body=manifest_bytes if relative == MANIFEST else contents[relative],
            ContentType=content_type(relative),
            ChecksumAlgorithm="SHA256",  # S3 verifies the upload against it
        )
    return result


def checked_out_branch(repository: Path) -> str | None:
    """Name of the branch checked out in `repository`, or None for a detached HEAD.

    Reads `.git/HEAD` directly (following a submodule's `gitdir:` file) instead of running git.
    """
    git = repository / ".git"
    if git.is_file():  # a submodule or worktree: "gitdir: <path>"
        gitdir = git.read_text().strip().removeprefix("gitdir:").strip()
        git = (repository / gitdir).resolve()
    head = (git / "HEAD").read_text().strip()
    return head.removeprefix("ref: refs/heads/") if head.startswith("ref: refs/heads/") else None
