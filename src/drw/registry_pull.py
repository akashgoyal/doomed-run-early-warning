"""Download an image from any Docker registry (Docker Hub, mirror.gcr.io, a company mirror) into a
`docker save`-style tar that `udocker load` and `docker load` accept. Standard library only.

    python -m drw.registry_pull <mirror> <image:tag> <out.tar>

<mirror> is host[/prefix] (https://host/v2/<prefix>/<image>, e.g. mirror.gcr.io or
artifactory.example.com/dockerhub) or a full base URL (<base>/v2/<image>, e.g.
https://artifactory.example.com/artifactory/api/docker/dockerhub).

Used by drw.sandbox when DRW_IMAGE_MIRROR is set: <mirror>/<image> is fetched and saved under the
original name, so the runner and the task metadata keep the Docker Hub names. Handles token
authentication, multi-platform indexes (picks linux/amd64), and blob redirects to storage hosts
(the Authorization header is not forwarded there). Layers are verified against their sha256.

A registry that needs a login (e.g. a company Artifactory): set DRW_REGISTRY_USER and
DRW_REGISTRY_PASSWORD (an API key works as the password), or log in once with any tool that writes
~/.docker/config.json ("auths" entries are read). Credentials are only sent to the registry host and
its token service, never logged.
"""
from __future__ import annotations

import base64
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
UA = "drw-registry-pull/1.0"


def _mirror_host(m: str) -> str:
    m = m.strip()
    return (urlparse(m).hostname if "//" in m else m.partition("/")[0]) or ""


def credentials(host: str, env_ok: bool = False) -> tuple[str, str] | None:
    """(user, password) for a registry host. DRW_REGISTRY_USER/PASSWORD go only to the IMAGE_MIRROR
    host (or DRW_REGISTRY_HOST), or where the caller says so (env_ok); else ~/.docker/config.json."""
    if host.endswith("docker.io") and os.environ.get("DOCKERHUB_USER") and os.environ.get("DOCKERHUB_TOKEN"):
        return os.environ["DOCKERHUB_USER"], os.environ["DOCKERHUB_TOKEN"]
    u, p = os.environ.get("DRW_REGISTRY_USER"), os.environ.get("DRW_REGISTRY_PASSWORD")
    allowed = {_mirror_host(os.environ.get("DRW_IMAGE_MIRROR", "")), os.environ.get("DRW_REGISTRY_HOST", "")} - {""}
    if u and p and (env_ok or host in allowed):
        return u, p
    path = os.path.join(os.environ.get("DOCKER_CONFIG", os.path.expanduser("~/.docker")), "config.json")
    try:
        auths = json.load(open(path)).get("auths", {})
    except Exception:  # noqa: BLE001
        return None
    for key, v in auths.items():
        if urlparse(key if "//" in key else "https://" + key).hostname == host and v.get("auth"):
            user, _, pw = base64.b64decode(v["auth"]).decode().partition(":")
            return user, pw
    return None


def _site(host: str) -> str:
    return ".".join(host.split(".")[-2:])


def _basic(c: tuple[str, str]) -> str:
    return "Basic " + base64.b64encode(f"{c[0]}:{c[1]}".encode()).decode()


class Registry:
    def __init__(self, mirror: str, env_creds: bool = False):
        self.env_creds = env_creds
        mirror = mirror.strip().rstrip("/")
        if mirror.startswith(("https://", "http://")):  # full base URL: <base>/v2/<image>
            self.base, self.prefix = mirror, ""
            self.host = urlparse(mirror).hostname or ""
        else:  # host[/repository prefix]: https://host/v2/<prefix>/<image>
            host, _, prefix = mirror.partition("/")
            self.base, self.host, self.prefix = f"https://{host}", host, prefix.strip("/")
        self.token = None
        self.auth_header: str | None = None
        self.scope = "pull"

    def repo(self, name: str) -> str:
        if "/" not in name:
            name = "library/" + name
        return f"{self.prefix}/{name}" if self.prefix else name

    def _req(self, url: str, accept: str | None = None, auth: bool = True, timeout: float = 60):
        h = {"User-Agent": UA}
        if accept:
            h["Accept"] = accept
        if auth and self.auth_header:
            h["Authorization"] = self.auth_header
        return _opener.open(urllib.request.Request(url, headers=h), timeout=timeout)

    def get(self, path: str, repo: str, accept: str | None = None, timeout: float = 60):
        """GET <base>/v2/<path>, with the login dance and manual redirects (no auth to other hosts)."""
        url = f"{self.base}/v2/{path}"
        for _ in range(2):
            try:
                return self._req(url, accept, timeout=timeout)
            except urllib.error.HTTPError as e:
                if e.code == 401 and self.auth_header is None:
                    self._login({k.lower(): v for k, v in e.headers.items()}.get("www-authenticate", ""), repo)
                    continue
                if e.code in (301, 302, 303, 307, 308):
                    loc = e.headers["Location"]
                    same = urlparse(loc).hostname in (None, self.host)
                    return self._req(loc if urlparse(loc).hostname else "{0.scheme}://{0.netloc}".format(urlparse(self.base)) + loc, accept,
                                     auth=same, timeout=timeout)
                raise
        raise RuntimeError(f"unauthorized at {url}")

    def call(self, method: str, url: str, repo: str, data=None, headers: dict | None = None, timeout: float = 600):
        """Any request (url absolute or relative to <base>/v2/). A 401 renews the login once when there is
        no body to resend; callers that stream a body make a body-less request first (HEAD/POST)."""
        if not url.startswith(("https://", "http://")):
            url = f"{self.base}/v2/{url}"
        for attempt in range(2):
            h = {"User-Agent": UA, **(headers or {})}
            if self.auth_header:
                h["Authorization"] = self.auth_header
            try:
                return _opener.open(urllib.request.Request(url, data=data, headers=h, method=method), timeout=timeout)
            except urllib.error.HTTPError as e:
                if e.code == 401 and attempt == 0 and data is None:
                    self.auth_header = None
                    self._login({k.lower(): v for k, v in e.headers.items()}.get("www-authenticate", ""), repo)
                    continue
                raise
        raise RuntimeError(f"unauthorized at {url}")

    def _login(self, www: str, repo: str):
        cred = credentials(self.host, self.env_creds)
        if www.lower().startswith("basic"):
            if not cred:
                raise RuntimeError(f"registry {self.host} needs a login: set DRW_REGISTRY_USER and DRW_REGISTRY_PASSWORD")
            self.auth_header = _basic(cred)
            return
        m = dict(re.findall(r'(\w+)="([^"]*)"', www))
        if "realm" not in m:
            raise RuntimeError(f"registry {self.host} asks for authentication without a token realm")
        q = f"?scope=repository:{repo}:{self.scope}" + (f"&service={m['service']}" if m.get("service") else "")
        h = {"User-Agent": UA}
        realm_host = urlparse(m["realm"]).hostname or ""
        if cred and _site(realm_host) == _site(self.host):  # the registry's own token service only
            h["Authorization"] = _basic(cred)
        try:
            with urllib.request.urlopen(urllib.request.Request(m["realm"] + q, headers=h), timeout=60) as r:
                d = json.loads(r.read())
        except urllib.error.HTTPError as e:
            hint = "" if cred else " (set DRW_REGISTRY_USER and DRW_REGISTRY_PASSWORD if it needs a login)"
            raise RuntimeError(f"token request to {urlparse(m['realm']).hostname} refused: {e.code}{hint}") from None
        self.token = d.get("token") or d.get("access_token") or ""
        self.auth_header = f"Bearer {self.token}"


def check_manifest(mirror: str, image: str, env_creds: bool = False) -> tuple[int, str]:
    """(HTTP status, note) of the image manifest at a registry, after the login dance. 200 = pull works."""
    if mirror.startswith("github:"):
        from drw.github_images import GitHubImages
        try:
            g = GitHubImages(mirror[len("github:"):])
            if g.has_image(image):
                return 200, ""
            return 404, ("not on GitHub yet" if g.token else
                         "not found, and no GitHub token (private repository): put GITHUB_TOKEN=... in office/secrets.env")
        except urllib.error.HTTPError as e:
            return e.code, "GitHub API refused (private repository needs a token: GITHUB_TOKEN or git's login)"
        except Exception as e:  # noqa: BLE001
            return 0, str(e)[:100]
    name, _, tag = image.partition(":")
    reg = Registry(mirror, env_creds)
    repo = reg.repo(name)
    try:
        with reg.get(f"{repo}/manifests/{tag or 'latest'}", repo, ACCEPT, timeout=20):
            return 200, ""
    except urllib.error.HTTPError as e:
        return e.code, e.read(300).decode("utf-8", "replace").replace("\n", " ")[:100]
    except RuntimeError as e:
        return 401, str(e)
    except Exception as e:  # noqa: BLE001
        return 0, str(e)[:100]


def pull_to_tar(mirror: str, image: str, out_tar: str, log=print) -> None:
    name, _, tag = image.partition(":")
    tag = tag or "latest"
    if mirror.startswith("github:"):  # task images kept as GitHub release assets (drw.github_images)
        from drw.github_images import GitHubImages
        src = GitHubImages(mirror[len("github:"):])
        man = json.loads(src.manifest(image)[0])
        save_tar(name, tag, man, lambda d: src.open_blob(image, d), out_tar, log)
        return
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
    save_tar(name, tag, man, lambda d: reg.get(f"{repo}/blobs/{d}", repo, timeout=600), out_tar, log)


def save_tar(name: str, tag: str, man: dict, open_blob, out_tar: str, log=print) -> None:
    """Write a `docker save`-style tar from an image manifest; open_blob(digest) returns a readable stream."""
    image = f"{name}:{tag}"
    tmp = tempfile.mkdtemp(prefix="drw-pull-", dir=os.path.dirname(os.path.abspath(out_tar)))
    try:
        def blob(digest: str, dest: str):
            h = hashlib.sha256()
            with open_blob(digest) as r, open(dest, "wb") as f:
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
            json.dump([{"Config": cfg_name, "RepoTags": [image], "Layers": layers}], f)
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
