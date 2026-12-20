"""Task images kept as GitHub release assets, for machines whose only way out is github.com.

One release per image, tag `img-<16 hex of sha256(image name)>`, title = image name, assets:
    manifest.json   the image manifest (linux/amd64), byte for byte as Docker Hub serves it
    manifest.type   its media type
    blobs.json      {sha256 hex: number of parts} for the config and each layer
    <hex>           a blob, or <hex>.part00, <hex>.part01, ... when over GitHub's 2 GB asset limit
    complete        uploaded last; a release without it is unfinished and is redone
Every blob is checked against its sha256 when the image is assembled (drw.registry_pull.save_tar).

Uploading runs in GitHub Actions (.github/workflows/mirror-task-images.yml, scripts/release_task_images.py).
Downloading: IMAGE_MIRROR=github:<owner>/<repo> on the pod. A private repository needs a token with
read access: GITHUB_TOKEN / GH_TOKEN, else a token in this clone's remote URL, `gh auth token`, or the
github.com login git already uses on this machine (`git credential fill`); it is sent only to api.github.com, and asset downloads follow GitHub's
redirect to its storage host without it. A public repository needs no token.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import urllib.error
import urllib.request

PART = 1900 * 1024 * 1024  # under GitHub's 2 GiB per-asset limit
UA = "drw-github-images/1.0"


def release_tag(image: str) -> str:
    return "img-" + hashlib.sha256(image.encode()).hexdigest()[:16]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_no_redirect = urllib.request.build_opener(_NoRedirect)


def github_token() -> str | None:
    for k in ("DRW_GITHUB_TOKEN", "GITHUB_TOKEN", "GH_TOKEN"):
        if os.environ.get(k):
            return os.environ[k]
    try:  # a token inside this clone's remote URL (https://<token>@github.com/... or user:<token>@)
        url = subprocess.run(["git", "-C", os.path.dirname(os.path.abspath(__file__)), "config", "--get",
                              "remote.origin.url"], capture_output=True, text=True, timeout=10).stdout.strip()
        m = re.match(r"https://([^@/]+)@github\.com/", url)
        if m:
            user, _, pw = m.group(1).partition(":")
            return pw or user
    except Exception:  # noqa: BLE001
        pass
    try:  # the gh CLI's login
        r = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=10)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except Exception:  # noqa: BLE001
        pass
    try:  # the login git already uses for github.com on this machine
        r = subprocess.run(["git", "credential", "fill"], input="protocol=https\nhost=github.com\n\n",
                           capture_output=True, text=True, timeout=15,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "true", "SSH_ASKPASS": "true"})
        for ln in r.stdout.splitlines():
            if ln.startswith("password="):
                return ln.split("=", 1)[1] or None
    except Exception:  # noqa: BLE001
        pass
    return None


class _Concat:
    """Read several streams one after the other (a blob split into parts)."""

    def __init__(self, openers):
        self.openers, self.cur = list(openers), None

    def read(self, n: int = -1) -> bytes:
        while True:
            if self.cur is None:
                if not self.openers:
                    return b""
                self.cur = self.openers.pop(0)()
            b = self.cur.read(n)
            if b:
                return b
            self.cur.close()
            self.cur = None

    def close(self):
        if self.cur is not None:
            self.cur.close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class GitHubImages:
    def __init__(self, repo: str, token: str | None = None):
        self.repo = repo.strip().strip("/")
        self.token = token if token is not None else github_token()
        self._assets: dict[str, dict[str, str]] = {}
        self._parts: dict[str, dict[str, int]] = {}

    def _api(self, path: str, accept: str = "application/vnd.github+json"):
        h = {"User-Agent": UA, "Accept": accept, "X-GitHub-Api-Version": "2022-11-28"}
        if self.token:
            h["Authorization"] = f"Bearer {self.token}"
        return _no_redirect.open(urllib.request.Request(f"https://api.github.com{path}", headers=h), timeout=60)

    def assets(self, tag: str) -> dict[str, str]:
        """{asset name: API url} of a release ({} if there is no such release)."""
        if tag not in self._assets:
            try:
                with self._api(f"/repos/{self.repo}/releases/tags/{tag}") as r:
                    rel = json.loads(r.read())
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return {}
                raise
            self._assets[tag] = {a["name"]: a["url"] for a in rel.get("assets", [])}
        return self._assets[tag]

    def _open(self, tag: str, name: str):
        if not self.token:  # public repository: plain download link
            req = urllib.request.Request(f"https://github.com/{self.repo}/releases/download/{tag}/{name}",
                                         headers={"User-Agent": UA})
            return urllib.request.urlopen(req, timeout=600)
        url = self.assets(tag).get(name)
        if not url:
            raise RuntimeError(f"release {tag} has no asset {name}")
        h = {"User-Agent": UA, "Accept": "application/octet-stream", "Authorization": f"Bearer {self.token}"}
        try:
            return _no_redirect.open(urllib.request.Request(url, headers=h), timeout=600)
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308):  # to GitHub's storage host: signed URL, no token
                return urllib.request.urlopen(urllib.request.Request(e.headers["Location"], headers={"User-Agent": UA}),
                                              timeout=600)
            raise

    def has_image(self, image: str) -> bool:
        if self.token:
            return "complete" in self.assets(release_tag(image))
        try:
            self._open(release_tag(image), "complete").close()
            return True
        except urllib.error.HTTPError:
            return False

    def manifest(self, image: str) -> tuple[bytes, str]:
        tag = release_tag(image)
        if not self.has_image(image):
            raise RuntimeError(f"{image}: not (completely) on GitHub yet (release {tag} in {self.repo})")
        with self._open(tag, "manifest.json") as r:
            body = r.read()
        with self._open(tag, "manifest.type") as r:
            ctype = r.read().decode().strip()
        with self._open(tag, "blobs.json") as r:
            self._parts[image] = json.loads(r.read())
        return body, ctype

    def open_blob(self, image: str, digest: str):
        tag, hx = release_tag(image), digest.split(":", 1)[1]
        if image not in self._parts:
            self.manifest(image)
        n = int(self._parts[image].get(hx, 1))
        if n <= 1:
            return self._open(tag, hx)
        return _Concat([lambda i=i: self._open(tag, f"{hx}.part{i:02d}") for i in range(n)])
