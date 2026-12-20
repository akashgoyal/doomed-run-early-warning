"""Can this machine download what the experiment needs? Read-only network probe (standard library).

    python3 scripts/probe_registries.py [image]      # image defaults to one experiment task image

Checks, with the real requests a pull makes:
  Docker Hub   token from auth.docker.io, then the task image's manifest from registry-1.docker.io
  mirror       DRW_IMAGE_MIRROR (e.g. a company Artifactory/Nexus proxy of Docker Hub), same manifest
  others       mirror.gcr.io (Google's Docker Hub cache), quay.io, ghcr.io, public.ecr.aws
  Python       pypi.org/simple and any configured index (PIP_INDEX_URL, UV_INDEX_URL, pip.conf)
  GitHub       github.com and objects.githubusercontent.com (llama.cpp source, udocker's PRoot)
  conda        conda.anaconda.org (CUDA toolkit for the llama.cpp build)
Proxy settings are shown by host only (no credentials).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from urllib.parse import urlparse

ACCEPT = ", ".join(["application/vnd.docker.distribution.manifest.v2+json",
                    "application/vnd.docker.distribution.manifest.list.v2+json",
                    "application/vnd.oci.image.index.v1+json", "application/vnd.oci.image.manifest.v1+json"])


def get(url: str, headers: dict | None = None, method: str = "GET", timeout: float = 15):
    req = urllib.request.Request(url, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(200000) if method == "GET" else b"", dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(2000), dict(e.headers or {})
    except Exception as e:  # noqa: BLE001
        return 0, str(e).encode()[:200], {}


def bearer_token(www_auth: str, repo: str) -> str | None:
    m = dict(re.findall(r'(\w+)="([^"]*)"', www_auth or ""))
    if "realm" not in m:
        return None
    url = f"{m['realm']}?service={m.get('service', '')}&scope=repository:{repo}:pull"
    code, body, _ = get(url)
    if code != 200:
        return None
    try:
        d = json.loads(body)
        return d.get("token") or d.get("access_token")
    except Exception:  # noqa: BLE001
        return None


def manifest(registry: str, repo: str, tag: str) -> tuple[int, str]:
    """HTTP status of the manifest request after the registry's token dance (200 = pull would work)."""
    url = f"https://{registry}/v2/{repo}/manifests/{tag}"
    code, body, h = get(url, {"Accept": ACCEPT}, method="HEAD")
    if code == 401:
        tok = bearer_token({k.lower(): v for k, v in h.items()}.get("www-authenticate", ""), repo)
        if tok:
            code, body, h = get(url, {"Accept": ACCEPT, "Authorization": f"Bearer {tok}"}, method="HEAD")
        else:
            return code, "token request refused"
    return code, body.decode("utf-8", "replace")[:120] if code not in (200,) else ""


def line(status: str, what: str, detail: str):
    print(f"  {status:8} {what:22} {detail}")


def main():
    image = sys.argv[1] if len(sys.argv) > 1 else None
    if not image:
        try:
            sys.path.insert(0, os.path.join(os.path.dirname(__file__)))
            from run_experiment import load_tasks
            image = load_tasks(os.path.join(os.path.dirname(__file__), "..", "data")).iloc[0]["docker_image"]
        except Exception:  # noqa: BLE001
            image = "swerebench/sweb.eval.x86_64.tox-dev_1776_tox-3904:latest"
    name, _, tag = image.partition(":")
    tag = tag or "latest"
    print(f"image tested: {image}")
    for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "NO_PROXY", "no_proxy"):
        if os.environ.get(k):
            v = os.environ[k]
            print(f"  proxy    {k:22} {urlparse(v).hostname or v.split(',')[0]}{' ...' if ',' in v else ''}")

    hub_ok = False
    code, _, _ = get("https://registry-1.docker.io/v2/")
    if code in (0, 403):
        line("BLOCKED", "Docker Hub registry", f"registry-1.docker.io/v2/ -> {code or 'no connection'} (a registry answers 401)")
    else:
        code, err = manifest("registry-1.docker.io", name, tag)
        hub_ok = code == 200
        line("OK" if hub_ok else "BLOCKED", "Docker Hub task image", f"manifest -> {code} {err}")
    mirror = os.environ.get("DRW_IMAGE_MIRROR", "").strip().rstrip("/")
    if mirror:
        host, _, prefix = mirror.partition("/")
        code, err = manifest(host, f"{prefix}/{name}".strip("/"), tag)
        line("OK" if code == 200 else "FAILED", "mirror task image", f"{mirror}/{image} -> {code} {err}")
    gcr_ok = False
    for reg in ("mirror.gcr.io", "quay.io", "ghcr.io", "public.ecr.aws"):
        if reg == "mirror.gcr.io":
            code, err = manifest(reg, name, tag)
            gcr_ok = code == 200
            line("OK" if gcr_ok else "INFO", "mirror.gcr.io image", f"-> {code or 'no connection'} (Google's copy of Docker Hub)")
        else:
            code, _, _ = get(f"https://{reg}/v2/")
            line("REACH" if code in (200, 401) else "BLOCKED", reg, f"/v2/ -> {code or 'no connection'}")

    code, _, _ = get("https://pypi.org/simple/udocker/", {"Accept": "text/html"})
    line("OK" if code == 200 else "BLOCKED", "pypi.org", f"/simple/udocker/ -> {code or 'no connection'}")
    idx = [os.environ.get(k) for k in ("PIP_INDEX_URL", "UV_INDEX_URL", "UV_DEFAULT_INDEX", "PIP_EXTRA_INDEX_URL") if os.environ.get(k)]
    try:
        out = subprocess.run([sys.executable, "-m", "pip", "config", "list"], capture_output=True, text=True, timeout=20).stdout
        idx += re.findall(r"index-url\s*=\s*'?([^'\s]+)", out)
    except Exception:  # noqa: BLE001
        pass
    for u in dict.fromkeys(idx):
        code, _, _ = get(u.rstrip("/") + "/udocker/", {"Accept": "text/html"})
        line("OK" if code == 200 else "FAILED", "configured index", f"{urlparse(u).hostname} -> {code}")
    for u, what in (("https://github.com/ggml-org/llama.cpp", "github.com"),
                    ("https://objects.githubusercontent.com/", "github downloads"),
                    ("https://conda.anaconda.org/conda-forge/channeldata.json", "conda-forge")):
        code, _, _ = get(u)
        line("OK" if code and code < 500 and code != 403 else "BLOCKED", what, f"-> {code or 'no connection'}")
    if hub_ok:
        print("task images: Docker Hub works")
    elif mirror and code == 200:
        print(f"task images: Docker Hub blocked, mirror {mirror} works")
    elif gcr_ok:
        print("task images: Docker Hub blocked, but mirror.gcr.io has the image: set IMAGE_MIRROR=mirror.gcr.io in office/config.env")
    else:
        print("task images: NOT reachable. Ask infra for a registry that proxies Docker Hub (Artifactory/Nexus) and set "
              "IMAGE_MIRROR=<host/path> in office/config.env, or bring the images as a file (see office/README.md)")


if __name__ == "__main__":
    main()
