"""Download an image from any Docker registry (Docker Hub, mirror.gcr.io, a company mirror) into a
`docker save`-style tar that `udocker load` and `docker load` accept. Standard library only.

    python -m drw.registry_pull <registry host[/path]> <image:tag> <out.tar>

Used by drw.sandbox when DRW_IMAGE_MIRROR is set: <mirror>/<image> is fetched and saved under the
original name, so the runner and the task metadata keep the Docker Hub names. Handles token
authentication, multi-platform indexes (picks linux/amd64), and blob redirects to storage hosts
(the Authorization header is not forwarded there). Layers are verified against their sha256.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from urllib.parse import urlparse

ACCEPT = ", ".join(["application/vnd.docker.distribution.manifest.list.v2+json",
                    "application/vnd.oci.image.index.v1+json",
                    "application/vnd.docker.distribution.manifest.v2+json",
                    "application/vnd.oci.image.manifest.v1+json"])


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


class Registry:
    def __init__(self, mirror: str):
        host, _, prefix = mirror.strip().rstrip("/").partition("/")
        self.host, self.prefix, self.token = host, prefix.strip("/"), None

    def repo(self, name: str) -> str:
        if "/" not in name:
            name = "library/" + name
        return f"{self.prefix}/{name}" if self.prefix else name

    def _req(self, url: str, accept: str | None = None, auth: bool = True, timeout: float = 60):
        h = {}
        if accept:
            h["Accept"] = accept
        if auth and self.token:
            h["Authorization"] = f"Bearer {self.token}"
        return _opener.open(urllib.request.Request(url, headers=h), timeout=timeout)

    def get(self, path: str, repo: str, accept: str | None = None, timeout: float = 60):
        """GET https://<host>/v2/<path>, with the token dance and manual redirects (no auth to other hosts)."""
        url = f"https://{self.host}/v2/{path}"
        for _ in range(2):
            try:
                return self._req(url, accept, timeout=timeout)
            except urllib.error.HTTPError as e:
                if e.code == 401 and self.token is None:
                    self._login({k.lower(): v for k, v in e.headers.items()}.get("www-authenticate", ""), repo)
                    continue
                if e.code in (301, 302, 303, 307, 308):
                    loc = e.headers["Location"]
                    same = urlparse(loc).hostname in (None, self.host)
                    return self._req(loc if urlparse(loc).hostname else f"https://{self.host}{loc}", accept,
                                     auth=same, timeout=timeout)
                raise
        raise RuntimeError(f"unauthorized at {url}")

    def _login(self, www: str, repo: str):
        m = dict(re.findall(r'(\w+)="([^"]*)"', www))
        if "realm" not in m:
            raise RuntimeError(f"registry {self.host} asks for authentication without a token realm")
        q = f"?scope=repository:{repo}:pull" + (f"&service={m['service']}" if m.get("service") else "")
        with urllib.request.urlopen(m["realm"] + q, timeout=60) as r:
            d = json.loads(r.read())
        self.token = d.get("token") or d.get("access_token") or ""


def pull_to_tar(mirror: str, image: str, out_tar: str, log=print) -> None:
    name, _, tag = image.partition(":")
    tag = tag or "latest"
    reg = Registry(mirror)
    repo = reg.repo(name)
    with reg.get(f"{repo}/manifests/{tag}", repo, ACCEPT) as r:
        man = json.loads(r.read())
    if "manifests" in man:  # multi-platform index
        pick = [m for m in man["manifests"] if m.get("platform", {}).get("os") == "linux"
                and m.get("platform", {}).get("architecture") == "amd64"]
        if not pick:
            raise RuntimeError(f"{image}: no linux/amd64 image in the index")
        with reg.get(f"{repo}/manifests/{pick[0]['digest']}", repo, ACCEPT) as r:
            man = json.loads(r.read())
    tmp = tempfile.mkdtemp(prefix="drw-pull-", dir=os.path.dirname(os.path.abspath(out_tar)))
    try:
        def blob(digest: str, dest: str):
            h = hashlib.sha256()
            with reg.get(f"{repo}/blobs/{digest}", repo, timeout=600) as r, open(dest, "wb") as f:
                while chunk := r.read(1 << 20):
                    h.update(chunk)
                    f.write(chunk)
            if "sha256:" + h.hexdigest() != digest:
                raise RuntimeError(f"{image}: blob {digest[:19]} failed its sha256 check")

        cfg_name = man["config"]["digest"].split(":")[1] + ".json"
        blob(man["config"]["digest"], os.path.join(tmp, cfg_name))
        # classic `docker save` layout, which both `docker load` and `udocker load` read: one folder per
        # layer with VERSION, json (id + parent chain) and layer.tar, plus manifest.json and repositories
        layers, parent = [], ""
        for k, layer in enumerate(man["layers"], 1):
            lid = hashlib.sha256((parent + layer["digest"]).encode()).hexdigest()
            os.makedirs(os.path.join(tmp, lid))
            log(f"  layer {k}/{len(man['layers'])} {layer.get('size', 0) / 1e6:.0f} MB")
            blob(layer["digest"], os.path.join(tmp, lid, "layer.tar"))  # gzip inside: tar and docker detect it
            with open(os.path.join(tmp, lid, "VERSION"), "w") as f:
                f.write("1.0")
            with open(os.path.join(tmp, lid, "json"), "w") as f:
                json.dump({"id": lid, **({"parent": parent} if parent else {})}, f)
            layers.append(f"{lid}/layer.tar")
            parent = lid
        with open(os.path.join(tmp, "manifest.json"), "w") as f:
            json.dump([{"Config": cfg_name, "RepoTags": [f"{name}:{tag}"], "Layers": layers}], f)
        with open(os.path.join(tmp, "repositories"), "w") as f:
            json.dump({name: {tag: parent}}, f)
        with tarfile.open(out_tar, "w") as t:
            for item in sorted(os.listdir(tmp)):
                t.add(os.path.join(tmp, item), arcname=item)
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    pull_to_tar(sys.argv[1], sys.argv[2], sys.argv[3])
