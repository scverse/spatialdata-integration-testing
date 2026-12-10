import hashlib
import io
import json
from urllib.error import HTTPError

import pytest

from spatialdata_data_converter import reference_stores
from spatialdata_data_converter.reference_stores import (
    PublishRefused,
    checked_out_branch,
    is_write_once,
    publish_reference_stores,
)

BUCKET = "bucket"
PREFIX = "spatialdata/reference_stores"
STORE = "storage-format-0.4_spatialdata-0.6.0"
ZIP = f"{STORE}/{STORE}.zarr.zip"
REQUIREMENTS = f"{STORE}/requirements.txt"


class _Missing(Exception):
    """Stands in for botocore's ClientError on a missing key."""

    response = {"Error": {"Code": "NoSuchKey"}}


class FakeS3:
    """The two calls the reference store uploader makes, backed by a dict."""

    def __init__(self, objects=None):
        self.objects = dict(objects or {})
        self.puts = []

    def get_object(self, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise _Missing()
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}

    def put_object(self, Bucket, Key, Body, ContentType=None, ChecksumAlgorithm=None):
        assert ChecksumAlgorithm == "SHA256"
        self.puts.append(Key)
        self.objects[(Bucket, Key)] = Body


@pytest.fixture
def folder(tmp_path):
    files = {
        "README.md": b"# Reference stores\n",
        "LICENSE": b"BSD-3-Clause\n",
        "object_description_data_model_1_0.md": b"# Reference object\n",
        REQUIREMENTS: b"spatialdata==0.6.0\n",
        ZIP: b"PK\x03\x04 not really a zip",
    }
    for relative, data in files.items():
        (tmp_path / relative).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / relative).write_bytes(data)
    manifest = {"files": {p: {"sha256": hashlib.sha256(d).hexdigest(), "size": len(d)} for p, d in files.items()}}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return tmp_path


def _key(relative):
    return f"{PREFIX}/{relative}"


def _published(folder):
    return {(BUCKET, _key(p.relative_to(folder).as_posix())): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_uploads_everything_manifest_last(folder):
    s3 = FakeS3()
    result = publish_reference_stores(s3, BUCKET, PREFIX, folder)
    assert s3.objects == _published(folder)
    assert s3.puts[-1] == _key("manifest.json")
    assert len(result.upload) == 6 and result.skip == []


def test_skips_what_is_published(folder):
    s3 = FakeS3(_published(folder))
    result = publish_reference_stores(s3, BUCKET, f"/{PREFIX}/", folder)
    assert s3.puts == []
    assert len(result.skip) == 6


def test_uploads_only_new_files(folder):
    published = _published(folder)
    del published[(BUCKET, _key(ZIP))]
    del published[(BUCKET, _key(REQUIREMENTS))]
    published[(BUCKET, _key("manifest.json"))] = b"{}"  # the previous manifest
    s3 = FakeS3(published)
    publish_reference_stores(s3, BUCKET, PREFIX, folder)
    assert s3.puts == [_key(REQUIREMENTS), _key(ZIP), _key("manifest.json")]


def test_replaces_readme_and_descriptions(folder):
    published = _published(folder)
    published[(BUCKET, _key("README.md"))] = b"old"
    s3 = FakeS3(published)
    publish_reference_stores(s3, BUCKET, PREFIX, folder)
    assert s3.puts == [_key("README.md")]


@pytest.mark.parametrize("relative", [ZIP, REQUIREMENTS])
def test_refuses_to_replace_write_once_files(folder, relative):
    published = _published(folder)
    published[(BUCKET, _key(relative))] = b"other bytes"
    published[(BUCKET, _key("README.md"))] = b"old"  # would be replaced, but nothing is uploaded
    s3 = FakeS3(published)
    with pytest.raises(PublishRefused, match="nothing was uploaded"):
        publish_reference_stores(s3, BUCKET, PREFIX, folder)
    assert s3.puts == []


def test_refuses_a_folder_that_does_not_match_its_manifest(folder):
    (folder / ZIP).write_bytes(b"changed after the manifest was written")
    s3 = FakeS3()
    with pytest.raises(PublishRefused, match="doesn't match its manifest.json"):
        publish_reference_stores(s3, BUCKET, PREFIX, folder)
    assert s3.puts == []


def test_refuses_a_folder_without_manifest(tmp_path):
    with pytest.raises(PublishRefused, match="does not exist"):
        publish_reference_stores(FakeS3(), BUCKET, PREFIX, tmp_path)


def test_dry_run_uploads_nothing(folder):
    s3 = FakeS3()
    result = publish_reference_stores(s3, BUCKET, PREFIX, folder, dry_run=True)
    assert s3.puts == [] and len(result.upload) == 6


class _Denied(Exception):
    """Stands in for botocore's ClientError when the credentials can't read the key."""

    response = {"Error": {"Code": "AccessDenied"}}


def test_access_denied_is_not_missing(folder):
    """A key that can't be read must not look unpublished: the write-once check would be skipped."""

    class DeniedS3(FakeS3):
        def get_object(self, Bucket, Key):
            raise _Denied()

    s3 = DeniedS3()
    with pytest.raises(_Denied):
        publish_reference_stores(s3, BUCKET, PREFIX, folder)
    assert s3.puts == []


PUBLIC_URL = "https://example.org/spatialdata/reference_stores"
NO_SUCH_KEY = (
    b"<?xml version='1.0'?><Error><Code>NoSuchKey</Code><Message>The specified key does not exist.</Message></Error>"
)


@pytest.fixture
def public(monkeypatch):
    """Serve `published` (relative path -> bytes) at PUBLIC_URL; record the requested URLs."""
    published, requested = {}, []

    def fake_urlopen(request, timeout=None):
        assert request.get_header("User-agent") == reference_stores.USER_AGENT  # not urllib's default
        url = request.full_url
        requested.append(url)
        relative = url.removeprefix(PUBLIC_URL + "/")
        if relative not in published:
            raise HTTPError(url, 404, "Not Found", {}, io.BytesIO(NO_SUCH_KEY))
        return io.BytesIO(published[relative])

    monkeypatch.setattr(reference_stores, "urlopen", fake_urlopen)
    return published, requested


def test_dry_run_with_public_url_needs_no_client(folder, public):
    published, requested = public
    published["README.md"] = (folder / "README.md").read_bytes()
    result = publish_reference_stores(None, BUCKET, PREFIX, folder, dry_run=True, public_url=PUBLIC_URL + "/")
    assert result.skip == ["README.md"] and len(result.upload) == 5
    assert requested[-1] == f"{PUBLIC_URL}/manifest.json"


def test_dry_run_with_public_url_reports_conflicts(folder, public):
    published, _ = public
    published[ZIP] = b"other bytes"
    with pytest.raises(PublishRefused, match="nothing was uploaded"):
        publish_reference_stores(None, BUCKET, PREFIX, folder, dry_run=True, public_url=PUBLIC_URL)


def test_dry_run_with_public_url_raises_on_other_errors(folder, monkeypatch):
    def forbidden(request, timeout=None):
        raise HTTPError(
            request.full_url,
            403,
            "Forbidden",
            {},
            io.BytesIO(b"<Error><Code>AccessDenied</Code></Error>"),
        )

    monkeypatch.setattr(reference_stores, "urlopen", forbidden)
    with pytest.raises(RuntimeError, match="HTTP 403"):
        publish_reference_stores(None, BUCKET, PREFIX, folder, dry_run=True, public_url=PUBLIC_URL)


def test_upload_needs_a_client(folder):
    with pytest.raises(ValueError, match="S3 client is needed"):
        publish_reference_stores(None, BUCKET, PREFIX, folder, public_url=PUBLIC_URL)


def test_write_once():
    assert is_write_once(ZIP) and is_write_once(REQUIREMENTS)
    assert not any(map(is_write_once, ["README.md", "LICENSE", "manifest.json", "object_description_data_model_1_0.md"]))


@pytest.mark.parametrize(
    ("head", "expected"), [("ref: refs/heads/main\n", "main"), ("ref: refs/heads/feature/x\n", "feature/x"), ("a" * 40, None)]
)
def test_checked_out_branch(tmp_path, head, expected):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text(head)
    assert checked_out_branch(tmp_path) == expected


def test_checked_out_branch_of_a_submodule(tmp_path):
    gitdir = tmp_path / "super" / ".git" / "modules" / "spatialdata"
    gitdir.mkdir(parents=True)
    (gitdir / "HEAD").write_text("ref: refs/heads/main\n")
    repository = tmp_path / "super" / "dependencies" / "spatialdata"
    repository.mkdir(parents=True)
    (repository / ".git").write_text("gitdir: ../../.git/modules/spatialdata\n")
    assert checked_out_branch(repository) == "main"
