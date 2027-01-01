"""Refresh reviewed installer artifacts and workflow action version refs."""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path
from typing import Any

from decorative_secrets.subprocess import CalledProcessError, check_output

GITHUB_PAGE_SIZE: int = 100


@cache
def get_github_json(endpoint: str) -> Any:
    """Read GitHub metadata through the configured GitHub CLI."""
    try:
        response: str = check_output(("gh", "api", endpoint), timeout=60)
    except CalledProcessError as error:
        if "HTTP 404" in str(error.stderr):
            return None
        error_message: str = (
            f"GitHub API lookup failed for {endpoint}; "
            "check GitHub authentication and retry."
        )
        raise SystemExit(error_message) from None
    return json.loads(response)


def parse_version(tag: str) -> tuple[int, int, int] | None:
    """Recognize stable semantic version tags."""
    match: re.Match[str] | None = re.fullmatch(
        r"v?(\d+)(?:\.(\d+))?(?:\.(\d+))?", tag
    )
    if match is None:
        return None
    return int(match[1]), int(match[2] or 0), int(match[3] or 0)


@cache
def get_latest_release(repository: str, prefix: str) -> dict[str, Any]:
    """Select a stable release for the requested product in a repository."""
    release: Any = get_github_json(f"repos/{repository}/releases/latest")
    if (
        isinstance(release, dict)
        and not release.get("draft")
        and not release.get("prerelease")
        and str(release.get("tag_name", "")).startswith(prefix)
        and parse_version(
            str(release.get("tag_name", "")).removeprefix(prefix)
        )
        is not None
    ):
        return release

    # A monorepo's latest release may belong to a different product.
    candidates: list[tuple[tuple[int, int, int], dict[str, Any]]] = []
    page: int = 1
    while True:
        releases: Any = get_github_json(
            f"repos/{repository}/releases?per_page={GITHUB_PAGE_SIZE}&page={page}"
        )
        if not isinstance(releases, list):
            error_message: str = f"Cannot list releases for {repository}."
            raise SystemExit(error_message)
        candidate: dict[str, Any]
        for candidate in releases:
            tag: str = str(candidate.get("tag_name", ""))
            version: tuple[int, int, int] | None = (
                parse_version(tag.removeprefix(prefix))
                if tag.startswith(prefix)
                else None
            )
            if (
                version is not None
                and not candidate.get("draft")
                and not candidate.get("prerelease")
            ):
                candidates.append((version, candidate))
        if len(releases) < GITHUB_PAGE_SIZE:
            break
        page += 1
    if not candidates:
        error_message = f"No stable release found for {repository}."
        raise SystemExit(error_message)
    return max(candidates, key=lambda candidate: candidate[0])[1]


if __name__ == "__main__":
    repository_directory: Path = Path(__file__).resolve().parents[2]
    manifest_path: Path = (
        repository_directory / "scripts/install/installer-artifacts.sha256"
    )
    requirements_path: Path = (
        repository_directory / "scripts/install/hatch-requirements.in"
    )
    entries: dict[str, list[tuple[str, str]]] = {}
    line: str
    for line in manifest_path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        repository: str
        previous_tag: str
        asset_name: str
        previous_digest: str
        repository, previous_tag, asset_name, previous_digest = line.split()
        entries.setdefault(repository, []).append((previous_tag, asset_name))

    updated_manifest: str = (
        "# Reviewed release pins and GitHub-published SHA-256 asset digests.\n"
        "# repository release-tag asset-name sha256\n"
    )
    updates: dict[Path, str] = {}
    required_assets: list[tuple[str, str]]
    error_message: str
    for repository, required_assets in entries.items():
        prefix: str = (
            "hatch-v"
            if repository == "pypa/hatch"
            else ""
            if repository == "astral-sh/uv"
            else "v"
        )
        release: dict[str, Any] = get_latest_release(repository, prefix)
        release_tag: str = release["tag_name"]
        release_version: str = release_tag.removeprefix(prefix)
        published_assets: dict[str, dict[str, Any]] = {
            asset["name"]: asset for asset in release["assets"]
        }
        updated_manifest += (
            f"\n# https://api.github.com/repos/{repository}"
            f"/releases/tags/{release_tag}\n"
        )
        for previous_tag, asset_name in required_assets:
            previous_version: str = previous_tag.removeprefix(prefix)
            updated_asset_name: str = (
                asset_name.replace(previous_version, release_version, 1)
                if repository in {"databricks/cli", "cli/cli"}
                else asset_name
            )
            asset: dict[str, Any] | None = published_assets.get(
                updated_asset_name
            )
            digest: str = str(asset.get("digest", "")) if asset else ""
            if re.fullmatch(r"sha256:[0-9a-f]{64}", digest) is None:
                error_message = (
                    f"Missing published SHA-256 digest for {repository} "
                    f"{release_tag} {updated_asset_name}; no files changed."
                )
                raise SystemExit(error_message)
            updated_manifest += (
                f"{repository} {release_tag} {updated_asset_name} "
                f"{digest.removeprefix('sha256:')}\n"
            )
        if repository == "pypa/hatch":
            updates[requirements_path] = f"hatch=={release_version}\n"
    updates[manifest_path] = updated_manifest

    action_versions: dict[str, str] = {}
    uses_pattern: re.Pattern[str] = re.compile(
        r"(?m)^(?P<prefix>[ \t]*(?:-[ \t]+)?uses:[ \t]*)"
        r"(?P<quote>['\"]?)(?P<action>[\w.-]+/[\w./-]+)"
        r"@(?P<reference>[^'\"\s#]+)(?P=quote)"
    )
    workflow_directory: Path = repository_directory / ".github" / "workflows"
    workflow_paths: list[Path] = sorted(
        (*workflow_directory.glob("*.yml"), *workflow_directory.glob("*.yaml"))
    )
    workflow_path: Path
    page: int
    tag: str
    version: tuple[int, int, int] | None
    for workflow_path in workflow_paths:
        content: str = workflow_path.read_text(encoding="utf-8")
        match: re.Match[str]
        for match in reversed(list(uses_pattern.finditer(content))):
            reference: str = match["reference"]
            if (
                re.fullmatch(r"[0-9a-fA-F]{40,64}", reference)
                or re.fullmatch(r"v?\d+(?:\.\d+){0,2}", reference) is None
            ):
                continue
            action: str = match["action"]
            repository = "/".join(action.split("/")[:2])
            if repository not in action_versions:
                version_tags: list[tuple[tuple[int, int, int], str]] = []
                page = 1
                while True:
                    tags: Any = get_github_json(
                        f"repos/{repository}/tags?per_page={GITHUB_PAGE_SIZE}"
                        f"&page={page}"
                    )
                    if not isinstance(tags, list):
                        error_message = (
                            f"Cannot list action tags for {repository}."
                        )
                        raise SystemExit(error_message)
                    tag_metadata: dict[str, Any]
                    for tag_metadata in tags:
                        tag = tag_metadata["name"]
                        version = parse_version(tag)
                        if version is not None:
                            version_tags.append((version, tag))
                    if len(tags) < GITHUB_PAGE_SIZE:
                        break
                    page += 1
                if not version_tags:
                    error_message = (
                        f"No stable action version found for {repository}."
                    )
                    raise SystemExit(error_message)
                action_versions[repository] = max(version_tags)[1]
            replacement: str = (
                f"{match['prefix']}{match['quote']}{action}"
                f"@{action_versions[repository]}{match['quote']}"
            )
            content = (
                content[: match.start()] + replacement + content[match.end() :]
            )
        updates[workflow_path] = content

    # Complete every metadata/integrity check before changing any file.
    destination: Path
    updated_content: str
    for destination, updated_content in updates.items():
        if destination.read_text(encoding="utf-8") != updated_content:
            destination.write_text(updated_content, encoding="utf-8")
            print(f"Updated {destination.relative_to(repository_directory)}")
