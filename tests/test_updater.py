"""Release checking, checksum handling and download against mocked GitHub."""

from __future__ import annotations

import hashlib
from pathlib import Path

import httpx
import pytest

from doklady_import.core.updater import (
    UpdateError,
    Updater,
    is_installer,
    is_newer,
    parse_release,
    parse_sha256sums,
    sha256_of,
)

RELEASE: dict[str, object] = {
    "tag_name": "v0.2.0",
    "html_url": "https://github.com/petrgru/doklady-import/releases/tag/v0.2.0",
    "assets": [
        {
            "name": "DokladyImport-Setup-0.2.0.exe",
            "browser_download_url": "https://dl.test/setup.exe",
        },
        {
            "name": "sha256sums.txt",
            "browser_download_url": "https://dl.test/sha256sums.txt",
        },
    ],
}


def test_is_newer_semver() -> None:
    assert is_newer("0.1.0", "0.2.0") is True
    assert is_newer("0.2.0", "0.2.0") is False
    assert is_newer("0.10.0", "0.9.0") is False
    assert is_newer("0.1.0", "not-a-version") is False


def test_parse_release_targets_installer() -> None:
    release = parse_release(RELEASE)
    assert release.version == "0.2.0"
    assert release.installer() is not None
    assert release.installer().name == "DokladyImport-Setup-0.2.0.exe"  # type: ignore[union-attr]
    assert is_installer(Path("DokladyImport-Setup-0.2.0.exe"))
    assert not is_installer(Path("DokladyImport-0.2.0.exe"))


def test_parse_sha256sums() -> None:
    sums = parse_sha256sums(
        "abc123  DokladyImport-Setup-0.2.0.exe\n"
        "*def456 sha256sums.txt\n"
        "\n"
        "broken line\n"
    )
    assert sums["DokladyImport-Setup-0.2.0.exe"] == "abc123"
    assert sums["sha256sums.txt"] == "def456"


def test_check_uses_etag_and_detects_newer(tmp_path: Path) -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.headers.get("If-None-Match") == '"etag1"':
            return httpx.Response(304)
        return httpx.Response(200, json=RELEASE, headers={"ETag": '"etag1"'})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        updater = Updater(client, "0.1.0", tmp_path)
        release = updater.check()
        assert release is not None and release.version == "0.2.0"
        assert updater.check() is None  # 304 -> nothing new
    assert calls[1].headers["If-None-Match"] == '"etag1"'


def test_check_rate_limit_raises(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"message": "rate limit"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(UpdateError, match="limit"):
            Updater(client, "0.1.0", tmp_path).check()


def test_download_verifies_sha256(tmp_path: Path) -> None:
    payload = b"MZ executable"
    digest = hashlib.sha256(payload).hexdigest()

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("sha256sums.txt"):
            return httpx.Response(200, text=f"{digest}  DokladyImport-Setup-0.2.0.exe")
        return httpx.Response(200, content=payload)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        updater = Updater(client, "0.1.0", tmp_path)
        release = parse_release(RELEASE)
        dest = updater.download(release)
    assert dest.read_bytes() == payload
    assert sha256_of(dest) == digest


def test_download_rejects_corrupt_file(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("sha256sums.txt"):
            return httpx.Response(200, text="0" * 64 + "  DokladyImport-Setup-0.2.0.exe")
        return httpx.Response(200, content=b"USPOSLEK")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(UpdateError, match="sha256"):
            Updater(client, "0.1.0", tmp_path).download(parse_release(RELEASE))
    assert not list(tmp_path.glob("*.exe"))
