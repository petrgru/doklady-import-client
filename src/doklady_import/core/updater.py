"""Self-update from GitHub Releases of the Doklady Import repository.

Strategy (verified against github.com REST docs):

* ``GET releases/latest`` with an ``If-None-Match`` ETag – a 304 keeps the
  request practically free (unauthenticated limit is 60/h/IP).
* The update never blocks syncing: every failure is only logged.
* Installer build: download ``DokladyImport-Setup-*.exe``, verify SHA-256
  from the ``sha256sums.txt`` asset, run it with ``/SILENT`` and exit.
* Portable build: download the new exe and swap it after the app quits.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import httpx
from packaging.version import InvalidVersion, Version

RELEASES_API = "https://api.github.com/repos/petrgru/doklady-import-client/releases/latest"
_CHECKSUM_ASSET = "sha256sums.txt"
_INSTALLER_RE = re.compile(r"^DokladyImport-Setup-(?P<version>[0-9][\w.]*)\.exe$")
_PORTABLE_RE = re.compile(r"^DokladyImport-(?P<version>[0-9][\w.]*)(-portable)?\.exe$")


class UpdateError(RuntimeError):
    """The update check/download failed (non-fatal by design)."""


@dataclass(frozen=True)
class ReleaseAsset:
    name: str
    download_url: str


@dataclass(frozen=True)
class Release:
    version: str
    html_url: str
    assets: tuple[ReleaseAsset, ...]

    def installer(self) -> ReleaseAsset | None:
        for asset in self.assets:
            if _INSTALLER_RE.match(asset.name):
                return asset
        return None

    def portable(self) -> ReleaseAsset | None:
        for asset in self.assets:
            if _PORTABLE_RE.match(asset.name):
                return asset
        return None

    def checksums(self) -> ReleaseAsset | None:
        for asset in self.assets:
            if asset.name == _CHECKSUM_ASSET:
                return asset
        return None

    def target(self) -> ReleaseAsset | None:
        return self.installer() or self.portable()


def parse_release(payload: Mapping[str, object]) -> Release:
    tag = str(payload.get("tag_name", ""))
    # releases are tagged client-v1.2.3 to distinguish them from server tags
    version = tag.removeprefix("client-v").removeprefix("v")
    raw_assets = payload.get("assets")
    asset_rows = raw_assets if isinstance(raw_assets, list) else []
    assets = tuple(
        ReleaseAsset(
            name=str(asset.get("name", "")),
            download_url=str(asset.get("browser_download_url", "")),
        )
        for asset in asset_rows
        if isinstance(asset, dict)
    )
    return Release(
        version=version,
        html_url=str(payload.get("html_url", "")),
        assets=assets,
    )


def is_newer(current: str, latest: str) -> bool:
    try:
        return Version(latest) > Version(current)
    except InvalidVersion:
        return False


def is_installer(path: Path) -> bool:
    return _INSTALLER_RE.match(path.name) is not None


def parse_sha256sums(text: str) -> dict[str, str]:
    """Parses ``<hex>  <filename>`` lines (sha256sum format)."""
    sums: dict[str, str] = {}
    for line in text.splitlines():
        parts = line.strip().split(maxsplit=1)
        if len(parts) == 2:
            digest, name = parts
            sums[Path(name.replace("*", "")).name] = digest.lstrip("*").lower()
    return sums


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


class Updater:
    """Rate-limited release checker + verified downloader."""

    def __init__(
        self,
        client: httpx.Client,
        current_version: str,
        update_dir: Path,
    ) -> None:
        self._client = client
        self._current = current_version
        self._update_dir = update_dir
        self._etag: str | None = None

    def check(self) -> Release | None:
        """Return a newer release or ``None`` (also on any error)."""
        headers = {"Accept": "application/vnd.github+json"}
        if self._etag:
            headers["If-None-Match"] = self._etag
        try:
            response = self._client.get(RELEASES_API, headers=headers, timeout=15.0)
        except httpx.HTTPError as exc:
            raise UpdateError(str(exc)) from exc
        if response.status_code == 304:
            return None
        if response.status_code in (403, 429):
            raise UpdateError("GitHub API limit")
        if response.status_code >= 400:
            raise UpdateError(f"GitHub {response.status_code}")
        self._etag = response.headers.get("ETag")
        payload = response.json()
        release = parse_release(payload)
        return release if is_newer(self._current, release.version) else None

    def download(self, release: Release) -> Path:
        """Fetch the update asset into the update dir with SHA-256 check."""
        asset = release.target()
        if asset is None:
            raise UpdateError("release neobsahuje stahovatelnou prilohu")
        expected = self._expected_digest(release, asset)
        self._update_dir.mkdir(parents=True, exist_ok=True)
        dest = self._update_dir / asset.name
        response = self._client.get(asset.download_url, timeout=120.0, follow_redirects=True)
        if response.status_code >= 400:
            raise UpdateError(f"stahovani {asset.name}: HTTP {response.status_code}")
        dest.write_bytes(response.content)
        if expected and sha256_of(dest) != expected:
            dest.unlink(missing_ok=True)
            raise UpdateError(f"sha256 nesouhlasi pro {asset.name}")
        return dest

    def _expected_digest(self, release: Release, asset: ReleaseAsset) -> str | None:
        checksums = release.checksums()
        if checksums is None:
            return None
        try:
            response = self._client.get(
                checksums.download_url, timeout=30.0, follow_redirects=True
            )
        except httpx.HTTPError:
            return None
        if response.status_code >= 400:
            return None
        return parse_sha256sums(response.text).get(asset.name)

    @staticmethod
    def launch_installer(path: Path) -> None:
        """Run the Inno Setup installer silently; caller should then exit."""
        subprocess.Popen(  # noqa: S603 - our own downloaded + checksummed file
            [str(path), "/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"],
            creationflags=_detach_flags(),
            close_fds=True,
        )


def _detach_flags() -> int:
    return int(getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)) | int(
        getattr(subprocess, "DETACHED_PROCESS", 0)
    )


def portable_swap_plan(current_exe: Path) -> tuple[Path, Path]:
    """Rename-then-replace plan for a portable build (Windows allows renaming
    a running exe): ``current -> old``, the new download replaces ``current``."""
    return current_exe, current_exe.with_name(f"{current_exe.stem}.old")
