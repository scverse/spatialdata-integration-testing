"""Pure helpers of the tutorials render run: normalize executed notebooks, stamp their provenance, write the lock file.

No dependency on the instance configuration (config.py), so they can be unit tested; the orchestration lives in
render.py.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

# notebook-level metadata key the tutorials' docs extension reads (banner on each tutorial page)
METADATA_KEY = "spatialdata_tutorials"
# where the lock file lives in the tutorials repository; the metadata points to it
LOCK_FILE = "render/environment.lock"

# "<object at 0x7f3c...>" in reprs differs on every run
_ADDRESS = re.compile(r"(?<= at )0x[0-9a-fA-F]+")


def _clean_text(text: str, replacements: list[tuple[str, str]]) -> str:
    for old, new in replacements:
        text = text.replace(old, new)
    return _ADDRESS.sub("0x...", text)


def normalize_notebook(nb, replacements: Mapping[str, str]) -> None:
    """Strip what differs between runs without changing what the tutorial shows (in place).

    - papermill's notebook and cell metadata (timings, the input/output paths, the environment) and the
      kernel's per-cell execution timestamps;
    - stderr streams: the docs don't show them (`nb_output_stderr = "remove"` in the tutorials' conf.py),
      and they are mostly warnings with absolute paths into the environment;
    - `replacements` (e.g. absolute paths of the render run's folders -> relative ones) and memory addresses
      in all remaining text outputs.
    """
    # longest first, so a path is replaced before any of its prefixes
    pairs = sorted(((k, v) for k, v in replacements.items() if k), key=lambda kv: -len(kv[0]))
    nb.metadata.pop("papermill", None)
    for cell in nb.cells:
        cell.metadata.pop("papermill", None)
        cell.metadata.pop("execution", None)
        if cell.cell_type != "code":
            continue
        outputs = []
        for out in cell.outputs:
            if out.output_type == "stream":
                if out.name == "stderr":
                    continue
                out.text = _clean_text(out.text, pairs)
            elif out.output_type in ("display_data", "execute_result"):
                for mime, value in out.data.items():
                    if isinstance(value, str) and not _is_binary_mime(mime):
                        out.data[mime] = _clean_text(value, pairs)
            elif out.output_type == "error":
                out.traceback = [_clean_text(line, pairs) for line in out.traceback]
            outputs.append(out)
        cell.outputs = outputs


def _is_binary_mime(mime: str) -> bool:
    # base64 payloads (image/png, ...); SVG is text
    return mime.startswith(("image/", "video/", "audio/")) and mime != "image/svg+xml"


def execution_date(nb) -> str | None:
    """Date (UTC, YYYY-MM-DD) papermill finished executing the notebook; read it before normalize_notebook."""
    end = nb.metadata.get("papermill", {}).get("end_time")
    return end[:10] if end else None


def stamp_notebook(nb, *, executed: str, commit: str, run: str, packages: Mapping[str, str], python: str) -> None:
    """Record where the outputs come from, in the notebook metadata (in place)."""
    nb.metadata[METADATA_KEY] = {
        "executed": executed,
        "commit": commit,
        "run": run,
        "environment": LOCK_FILE,
        "packages": dict(packages),
        "python": python,
    }


def installed_versions(distributions: Iterable[tuple[str, str]]) -> dict[str, str]:
    """{canonical name: version}, sorted by name, from (name, version) pairs (duplicates: last one wins)."""
    versions = {canonicalize_name(name): version for name, version in distributions}
    return dict(sorted(versions.items()))


def key_package_versions(versions: Mapping[str, str], names: Iterable[str]) -> dict[str, str]:
    """Versions of the packages named in the metadata; raise if one is missing or not a plain release.

    The render run is about the *released* packages: a pre-release, dev or local version (e.g. an editable
    install from a checkout, `0.6.2.dev3+g1234abc`) means the environment is not what it claims to be.
    """
    out, problems = {}, []
    for name in names:
        version = versions.get(canonicalize_name(name))
        if version is None:
            problems.append(f"{name}: not installed")
            continue
        try:
            v = Version(version)
        except InvalidVersion:
            problems.append(f"{name}: unparsable version {version!r}")
            continue
        if v.is_prerelease or v.is_devrelease or v.local:
            problems.append(f"{name}: {version} is not a release")
        out[name] = version
    if problems:
        raise ValueError("render environment has no released version of: " + "; ".join(problems))
    return out


def lock_file_text(versions: Mapping[str, str], header: Mapping[str, str]) -> str:
    """The lock file: `name==version` lines (pip install -r compatible) under a commented header."""
    lines = [
        "# Environment the tutorials' outputs were generated in (render run of spatialdata-integration-testing).",
        "# Python packages only; recreate with `pip install -r environment.lock` (CPU-only torch: add",
        "# `--extra-index-url https://download.pytorch.org/whl/cpu`).",
        "#",
        *(f"# {key}: {value}" for key, value in header.items()),
        "",
        *(f"{name}=={version}" for name, version in sorted(versions.items())),
    ]
    return "\n".join(lines) + "\n"
