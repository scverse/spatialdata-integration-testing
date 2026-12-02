"""Version helpers without dependencies on the instance configuration (unit-testable)."""

from __future__ import annotations

from packaging.version import InvalidVersion, Version


def latest_release_tag(tags: list[str]) -> str | None:
    """The tag of the highest final release (post-releases count, pre-/dev-releases don't), with or without 'v'.

    Not just the newest 'v*' tag: spatialdata tagged 0.9.0 without the 'v' and has v0.9.1a1 after it.
    """
    releases = []
    for tag in tags:
        try:
            version = Version(tag[1:] if tag[:1] in 'vV' else tag)
        except InvalidVersion:
            continue
        if not (version.is_prerelease or version.is_devrelease or version.local):
            releases.append((version, tag))
    return max(releases)[1] if releases else None
