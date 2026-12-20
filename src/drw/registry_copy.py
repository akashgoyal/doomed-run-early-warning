"""Copy the task images from Docker Hub into your own registry (e.g. a company Artifactory), with no
Docker needed. Standard library only.

    # one machine that reaches both Docker Hub and your registry:
    python -m drw.registry_copy --to artifactory.company.com/docker-local
    # two steps, when no single machine reaches both (files carried in between):
    python -m drw.registry_copy --to dir:/big/disk/images          # on a machine with Docker Hub access
    python -m drw.registry_copy --from dir:/big/disk/images --to artifactory.company.com/docker-local

Images come from office/task_images.txt (--images to change). Each image keeps its name under the
target: artifactory.company.com/docker-local/swerebench/sweb.eval...:latest, so the experiment then
uses IMAGE_MIRROR=artifactory.company.com/docker-local.

- Streams each layer from source to target (nothing is stored in the one-machine mode); layers the
  target already has are skipped, so shared base layers go up once and a rerun resumes.
- Images whose manifest is already in the target are skipped (--force to copy again).
- The registry checks every layer against its sha256; the directory mode checks them on write.
- Logins: target DRW_REGISTRY_USER / DRW_REGISTRY_PASSWORD (an API key), or ~/.docker/config.json.
  Docker Hub (optional; allows more downloads): DOCKERHUB_USER / DOCKERHUB_TOKEN. Anonymous Docker
  Hub downloads are limited (about 100 images per 6 hours per IP); on "too many requests" this waits
  and continues by itself.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import json
import os
import shutil
import sys
import threading
import time
import urllib.error
from pathlib import Path
from urllib.parse import quote, urlparse

from drw.registry_pull import ACCEPT, Registry

INDEX_TYPES = ("application/vnd.docker.distribution.manifest.list.v2+json", "application/vnd.oci.image.index.v1+json")
_print_lock = threading.Lock()


def log(*a):
    with _print_lock:
        print(time.strftime("%H:%M:%S"), *a, flush=True)


def _safe(image: str) -> str:
    return image.replace("/", "__").replace(":", "@")


def _wait_if_limited(e: urllib.error.HTTPError, what: str) -> bool:
    """Docker Hub's download limit: wait (Retry-After, else 10 min) and say so. True = retry."""
    if e.code != 429:
        return False
    wait = int(e.headers.get("Retry-After") or 600) if (e.headers.get("Retry-After") or "").isdigit() else 600
    log(f"rate limited at {what}; waiting {wait // 60} min (set DOCKERHUB_USER/DOCKERHUB_TOKEN for a higher limit)")
    time.sleep(wait)
    return True


# ----------------------------------------------------------------------------- sources and targets
class RegistryEnd:
    def __init__(self, where: str, push: bool):
        self.where = where
        self.push = push
        self._local = threading.local()

    def _r(self) -> Registry:  # one client per thread (tokens are per repository)
        if not hasattr(self._local, "reg"):
            self._local.reg = Registry(self.where, env_creds=self.push)
            self._local.reg.scope = "pull,push" if self.push else "pull"
        return self._local.reg

    def get_manifest(self, image: str) -> tuple[bytes, str]:
        name, _, tag = image.partition(":")
        r = self._r()
        repo = r.repo(name)
        r.auth_header = None
        for _ in range(20):
            try:
                with r.get(f"{repo}/manifests/{tag or 'latest'}", repo, ACCEPT) as resp:
                    body, ctype = resp.read(), resp.headers.get("Content-Type", "")
                if ctype in INDEX_TYPES or b'"manifests"' in body[:400]:
                    pick = [m for m in json.loads(body)["manifests"] if m.get("platform", {}).get("os") == "linux"
                            and m.get("platform", {}).get("architecture") == "amd64"]
                    if not pick:
                        raise RuntimeError("no linux/amd64 image in the index")
                    with r.get(f"{repo}/manifests/{pick[0]['digest']}", repo, ACCEPT) as resp:
                        body, ctype = resp.read(), resp.headers.get("Content-Type", "")
                return body, ctype or json.loads(body).get("mediaType", "")
            except urllib.error.HTTPError as e:
                if not _wait_if_limited(e, image):
                    raise
        raise RuntimeError(f"{image}: still rate limited")

    def open_blob(self, image: str, digest: str):
        name = image.partition(":")[0]
        r = self._r()
        repo = r.repo(name)
        for _ in range(20):
            try:
                return r.get(f"{repo}/blobs/{digest}", repo, timeout=600)
            except urllib.error.HTTPError as e:
                if e.code == 401:
                    r.auth_header = None
                    continue
                if not _wait_if_limited(e, digest[:19]):
                    raise
        raise RuntimeError(f"{digest[:19]}: still refused")

    # --- target side
    def has_manifest(self, image: str) -> bool:
        name, _, tag = image.partition(":")
        r = self._r()
        repo = r.repo(name)
        try:
            r.call("HEAD", f"{repo}/manifests/{tag or 'latest'}", repo, headers={"Accept": ACCEPT}, timeout=60).close()
            return True
        except urllib.error.HTTPError as e:
            if e.code in (404, 400):
                return False
            raise

    def has_blob(self, image: str, digest: str) -> bool:
        r = self._r()
        repo = r.repo(image.partition(":")[0])
        try:
            r.call("HEAD", f"{repo}/blobs/{digest}", repo, timeout=60).close()
            return True
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return False
            raise

    def put_blob(self, image: str, digest: str, stream, size: int):
        r = self._r()
        repo = r.repo(image.partition(":")[0])
        resp = r.call("POST", f"{repo}/blobs/uploads/", repo, data=b"", headers={"Content-Length": "0"}, timeout=60)
        loc = resp.headers["Location"]
        resp.close()
        if not urlparse(loc).hostname:
            loc = "{0.scheme}://{0.netloc}".format(urlparse(r.base)) + loc
        loc += ("&" if "?" in loc else "?") + "digest=" + quote(digest)
        r.call("PUT", loc, repo, data=stream, timeout=3600,
               headers={"Content-Type": "application/octet-stream", "Content-Length": str(size)}).close()

    def put_manifest(self, image: str, body: bytes, ctype: str):
        name, _, tag = image.partition(":")
        r = self._r()
        repo = r.repo(name)
        r.call("PUT", f"{repo}/manifests/{tag or 'latest'}", repo, data=body, timeout=120,
               headers={"Content-Type": ctype, "Content-Length": str(len(body))}).close()


class DirEnd:
    """blobs/sha256/<hex> shared by all images, manifests/<image>.json (+ .type)."""

    def __init__(self, path: str):
        self.p = Path(path)
        (self.p / "blobs" / "sha256").mkdir(parents=True, exist_ok=True)
        (self.p / "manifests").mkdir(parents=True, exist_ok=True)

    def _blob(self, digest: str) -> Path:
        return self.p / "blobs" / "sha256" / digest.split(":", 1)[1]

    def get_manifest(self, image: str) -> tuple[bytes, str]:
        f = self.p / "manifests" / (_safe(image) + ".json")
        if not f.exists():
            raise RuntimeError(f"{image}: not in {self.p}")
        return f.read_bytes(), (self.p / "manifests" / (_safe(image) + ".type")).read_text()

    def open_blob(self, image: str, digest: str):
        return open(self._blob(digest), "rb")

    def has_manifest(self, image: str) -> bool:
        return (self.p / "manifests" / (_safe(image) + ".json")).exists()

    def has_blob(self, image: str, digest: str) -> bool:
        return self._blob(digest).exists()

    def put_blob(self, image: str, digest: str, stream, size: int):
        dest = self._blob(digest)
        tmp = dest.with_name(dest.name + f".part{threading.get_ident()}")
        h = hashlib.sha256()
        with open(tmp, "wb") as f:
            while chunk := stream.read(1 << 20):
                h.update(chunk)
                f.write(chunk)
        if "sha256:" + h.hexdigest() != digest:
            tmp.unlink()
            raise RuntimeError(f"blob {digest[:19]} failed its sha256 check")
        os.replace(tmp, dest)

    def put_manifest(self, image: str, body: bytes, ctype: str):
        (self.p / "manifests" / (_safe(image) + ".type")).write_text(ctype)
        tmp = self.p / "manifests" / (_safe(image) + ".json.part")
        tmp.write_bytes(body)
        os.replace(tmp, self.p / "manifests" / (_safe(image) + ".json"))


def end(spec: str, push: bool):
    return DirEnd(spec[4:]) if spec.startswith("dir:") else RegistryEnd(spec, push)


# ----------------------------------------------------------------------------- copy
def copy_image(image: str, src, dst, force: bool = False) -> str:
    if not force and dst.has_manifest(image):
        return "already there"
    body, ctype = src.get_manifest(image)
    man = json.loads(body)
    blobs = [man["config"]] + man["layers"]
    sent = skipped = 0
    for b in blobs:
        d, size = b["digest"], int(b.get("size", 0))
        if dst.has_blob(image, d):
            skipped += size
            continue
        for attempt in range(4):
            try:
                with src.open_blob(image, d) as stream:
                    dst.put_blob(image, d, stream, size)
                break
            except Exception as e:  # noqa: BLE001  (network hiccup, expired token: start this blob again)
                if attempt == 3:
                    raise RuntimeError(f"layer {d[:19]}: {e}") from None
                time.sleep(5 * (attempt + 1))
        sent += size
    dst.put_manifest(image, body, ctype)
    return f"copied {sent / 1e6:,.0f} MB, {skipped / 1e6:,.0f} MB already there"


def main():
    root = Path(__file__).resolve().parents[2]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--to", required=True, help="registry host[/repository] or https://base, or dir:<path>")
    ap.add_argument("--from", dest="src", default="registry-1.docker.io", help="default Docker Hub; or dir:<path>")
    ap.add_argument("--images", default=str(root / "office" / "task_images.txt"))
    ap.add_argument("--only", default="", help="comma-separated image names (default: all in --images)")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    imgs = [x.strip() for x in open(a.images) if x.strip() and not x.startswith("#")]
    if a.only:
        imgs = [x for x in imgs if x in a.only.split(",")] or a.only.split(",")
    src, dst = end(a.src, push=False), end(a.to, push=True)
    if isinstance(dst, DirEnd):
        free = shutil.disk_usage(dst.p).free / 1e9
        log(f"{free:.0f} GB free at {dst.p} (all task images need roughly 60-100 GB)")
    log(f"{len(imgs)} images: {a.src} -> {a.to}, {a.workers} at a time")
    failed = []

    def one(img):
        t = time.time()
        try:
            return img, copy_image(img, src, dst, a.force), time.time() - t
        except Exception as e:  # noqa: BLE001
            return img, f"FAILED {str(e)[:200]}", time.time() - t

    with cf.ThreadPoolExecutor(a.workers) as ex:
        for k, (img, msg, dt) in enumerate(ex.map(one, imgs), 1):
            log(f"[{k}/{len(imgs)}] {img}: {msg} ({dt:.0f} s)")
            if msg.startswith("FAILED"):
                failed.append(img)
    if failed:
        log(f"{len(failed)} failed; run the same command again to retry them (finished images are skipped)")
        sys.exit(1)
    log("all images copied" + ("" if isinstance(dst, DirEnd) else f"; set IMAGE_MIRROR={a.to} in office/config.env"))


if __name__ == "__main__":
    main()
