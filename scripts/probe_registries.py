"""Can this machine download what the experiment needs? Read-only network probe (standard library).

    python3 scripts/probe_registries.py [image]      # image defaults to one experiment task image

1. Registries: the task image's manifest (after the login dance) from Docker Hub, IMAGE_MIRROR
   (DRW_IMAGE_MIRROR) and mirror.gcr.io; quay.io, ghcr.io, public.ecr.aws reachability.
   A refused request is retried with the system curl (the client uv and udocker use), and the
   answer's page title / Server header is shown, so a proxy refusal is told apart from the site's.
2. Company mirrors: hosts found in uv/pip/conda/npm/docker/apt/yum/maven/gradle settings, in
   environment variables, and in uv's own verbose output (where it really fetched udocker from).
   Each is checked for a Docker registry (root /v2/, Artifactory, Nexus), and every candidate that
   serves the task image is printed as a ready IMAGE_MIRROR value.
3. Python, GitHub and conda downloads.
Proxy settings are shown by host only; credentials are never printed.
"""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from urllib.parse import urlparse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from drw.registry_pull import _basic, check_manifest, credentials  # noqa: E402

UA = "drw-probe/1.0"
PUBLIC = {"pypi.org", "files.pythonhosted.org", "pypi.python.org", "conda.anaconda.org", "repo.anaconda.com",
          "anaconda.org", "github.com", "objects.githubusercontent.com", "raw.githubusercontent.com",
          "registry.npmjs.org", "registry-1.docker.io", "auth.docker.io", "index.docker.io", "docker.io",
          "mirror.gcr.io", "quay.io", "ghcr.io", "public.ecr.aws", "repo1.maven.org", "repo.maven.apache.org",
          "download.pytorch.org", "huggingface.co", "localhost", "astral.sh", "nvidia.github.io",
          "developer.download.nvidia.com", "security.ubuntu.com", "archive.ubuntu.com", "deb.debian.org",
          "ppa.launchpad.net", "packages.microsoft.com", "dl.fedoraproject.org", "mirrors.fedoraproject.org"}
COMMON_DOCKER_KEYS = ["docker", "docker-remote", "dockerhub", "docker-hub", "dockerhub-remote", "docker-virtual",
                      "docker-io", "docker-proxy", "hub-docker", "docker-public"]


def get(url: str, headers: dict | None = None, method: str = "GET", timeout: float = 15):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(200000) if method == "GET" else b"", dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(4000), dict(e.headers or {})
    except Exception as e:  # noqa: BLE001
        return 0, str(e).encode()[:200], {}


def who(body: bytes, headers: dict) -> str:
    """Short hint of who answered: the page title and/or the Server header."""
    h = {k.lower(): v for k, v in headers.items()}
    m = re.search(rb"<title>([^<]{1,80})</title>", body or b"", re.I)
    bits = [m.group(1).decode("utf-8", "replace").strip()] if m else []
    if h.get("server"):
        bits.append("server: " + h["server"][:30])
    return ("; ".join(bits))[:90]


def curl_code(url: str) -> str:
    if not shutil.which("curl"):
        return ""
    try:
        r = subprocess.run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "--max-time", "15", url],
                           capture_output=True, text=True, timeout=25)
        return r.stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def line(status: str, what: str, detail: str):
    print(f"  {status:8} {what:24} {detail}")


def reach(url: str, what: str, ok=lambda c: c == 200) -> bool:
    """One request; on failure also try curl and show who answered."""
    code, body, h = get(url)
    good = bool(ok(code))
    detail = f"{urlparse(url).path or '/'} -> {code or 'no connection'}"
    if not good:
        c = curl_code(url)
        if c and c != str(code):
            detail += f" (curl -> {c})"
            good = bool(ok(int(c))) if c.isdigit() else False
        hint = who(body, h)
        if hint:
            detail += f" [{hint}]"
    line("OK" if good else "BLOCKED", what, detail)
    return good


# ----------------------------------------------------------------------------- mirror discovery
def config_texts() -> list[tuple[str, str]]:
    home = os.path.expanduser("~")
    files = [os.environ.get("PIP_CONFIG_FILE"), f"{home}/.config/pip/pip.conf", f"{home}/.pip/pip.conf",
             "/etc/pip.conf", "/etc/xdg/pip/pip.conf", f"{sys.prefix}/pip.conf", "/opt/conda/pip.conf",
             os.environ.get("UV_CONFIG_FILE"), f"{home}/.config/uv/uv.toml", "/etc/uv/uv.toml",
             os.environ.get("CONDARC"), f"{home}/.condarc", f"{home}/.conda/.condarc", "/opt/conda/.condarc",
             "/opt/conda/condarc", "/etc/conda/.condarc", "/etc/conda/condarc", f"{home}/.npmrc", "/etc/npmrc",
             f"{home}/.docker/config.json", "/etc/containers/registries.conf",
             f"{home}/.config/containers/registries.conf", "/etc/docker/daemon.json", f"{home}/.m2/settings.xml",
             f"{home}/.gradle/gradle.properties", "/etc/apt/sources.list", f"{home}/.netrc"]
    files += glob.glob("/etc/apt/sources.list.d/*") + glob.glob("/etc/yum.repos.d/*.repo") + \
        glob.glob("/etc/conda/condarc.d/*") + glob.glob("/opt/conda/condarc.d/*")
    out = []
    for f in dict.fromkeys(x for x in files if x):
        try:
            if os.path.isfile(f):
                txt = open(f, errors="replace").read(200000)
                if f.endswith(".netrc"):  # only the machine names, never passwords
                    txt = " ".join("https://" + m for m in re.findall(r"machine\s+(\S+)", txt))
                if f.endswith("config.json"):  # only the registry names, never the auth values
                    try:
                        txt = " ".join("https://" + k.split("//")[-1] for k in json.loads(txt).get("auths", {}))
                    except Exception:  # noqa: BLE001
                        txt = ""
                out.append((f, txt))
        except OSError:
            pass
    env = " ".join(v for k, v in os.environ.items()
                   if re.search(r"PIP|UV_|CONDA|NPM|ARTIFACTORY|NEXUS|REGISTRY|INDEX|MIRROR|GOPROXY|HF_ENDPOINT|"
                                r"REPO|JFROG", k, re.I) or re.search(r"artifactory|nexus|jfrog", v, re.I))
    out.append(("environment", env))
    try:
        r = subprocess.run(["conda", "config", "--show", "--json"], capture_output=True, text=True, timeout=30)
        d = json.loads(r.stdout or "{}")
        out.append(("conda config", json.dumps({k: d.get(k) for k in ("channels", "channel_alias", "default_channels",
                                                                       "custom_channels", "custom_multichannels")})))
    except Exception:  # noqa: BLE001
        pass
    uv = shutil.which("uv") or os.path.expanduser("~/.local/bin/uv")
    if os.path.exists(uv):  # where uv really goes for a package (config files we may not know about)
        try:
            r = subprocess.run([uv, "-v", "pip", "compile", "-", "--no-cache", "-q"], input="udocker\n",
                               capture_output=True, text=True, timeout=90)
            out.append(("uv (where it fetched udocker)", r.stderr[-20000:] + r.stdout[-2000:]))
        except Exception:  # noqa: BLE001
            pass
    return out


def discover() -> dict[str, dict]:
    """Company hosts seen in settings: {host: {"sources": [...], "urls": [...]}}."""
    proxies = {urlparse(os.environ.get(k, "")).hostname for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")}
    hosts: dict[str, dict] = {}
    for src, txt in config_texts():
        for url in re.findall(r"https?://[A-Za-z0-9.\-]+(?::\d+)?[^\s'\"<>,;)\]]*", txt):
            h = urlparse(url).hostname or ""
            if not h or h in PUBLIC or h in proxies or re.fullmatch(r"[\d.]+", h) or "." not in h \
                    or h.endswith((".anaconda.org", ".pythonhosted.org", ".github.com", ".githubusercontent.com",
                                   ".ubuntu.com", ".debian.org", ".docker.io", ".docker.com", ".astral.sh")):
                continue
            e = hosts.setdefault(h, {"sources": [], "urls": []})
            if src not in e["sources"]:
                e["sources"].append(src)
            if len(e["urls"]) < 20:
                e["urls"].append(url)
    return hosts


def docker_candidates(host: str, urls: list[str]) -> tuple[list[str], list[str]]:
    """IMAGE_MIRROR forms worth trying on a host, and notes on what the host is."""
    cand, notes = [], []
    cred = credentials(host, env_ok=True)
    auth = {"Authorization": _basic(cred)} if cred else {}
    code, _, _ = get(f"https://{host}/v2/", auth)
    if code in (200, 401):
        notes.append(f"registry API at /v2/ ({code})")
        cand.append(host)
    art = any("/artifactory/" in u for u in urls)
    if not art:
        c, b, _ = get(f"https://{host}/artifactory/api/system/ping")
        art = c == 200 and b.strip().startswith(b"OK")
    if art:
        keys: list[str] = []
        c, b, _ = get(f"https://{host}/artifactory/api/repositories?packageType=docker", auth)
        if c == 200:
            try:
                keys = [r["key"] for r in json.loads(b)]
                notes.append(f"Artifactory, docker repositories: {', '.join(keys[:12]) or 'none listed'}")
            except Exception:  # noqa: BLE001
                pass
        else:
            notes.append(f"Artifactory (repository list -> {c}; trying usual names)")
        for k in keys or COMMON_DOCKER_KEYS:
            cand += [f"{host}/{k}", f"https://{host}/artifactory/api/docker/{k}"]
    c, b, _ = get(f"https://{host}/service/rest/v1/repositories", auth)
    if c == 200:
        try:
            reps = [r for r in json.loads(b) if r.get("format") == "docker"]
            notes.append(f"Nexus, docker repositories: {', '.join(r['name'] for r in reps[:12]) or 'none listed'}")
            cand += [f"https://{host}/repository/{r['name']}" for r in reps]
        except Exception:  # noqa: BLE001
            pass
    return list(dict.fromkeys(cand)), notes


# ----------------------------------------------------------------------------- main
def main():
    image = sys.argv[1] if len(sys.argv) > 1 else None
    if not image:
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            from run_experiment import load_tasks
            image = load_tasks(os.path.join(os.path.dirname(__file__), "..", "data")).iloc[0]["docker_image"]
        except Exception:  # noqa: BLE001
            image = "swerebench/sweb.eval.x86_64.tox-dev_1776_tox-3904:latest"
    print(f"image tested: {image}")
    for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "NO_PROXY", "no_proxy"):
        if os.environ.get(k):
            v = os.environ[k]
            print(f"  proxy    {k:24} {urlparse(v).hostname or v.split(',')[0]}{' ...' if ',' in v else ''}")

    print(" registries:")
    working: list[str] = []
    for mirror, what in (("registry-1.docker.io", "Docker Hub"), (os.environ.get("DRW_IMAGE_MIRROR", ""), "IMAGE_MIRROR"),
                         ("mirror.gcr.io", "mirror.gcr.io (Google)")):
        if not mirror:
            continue
        code, note = check_manifest(mirror, image)
        detail = f"{mirror}: task image manifest -> {code or 'no connection'}"
        if code != 200 and mirror.startswith("github:"):
            detail += f" [{note[:80]}]"
        elif code != 200:
            host = urlparse(mirror if "//" in mirror else "https://" + mirror).hostname
            c, b, h = get(f"https://{host}/v2/")
            cc = curl_code(f"https://{host}/v2/")
            detail += f"; /v2/ -> {c}" + (f" (curl -> {cc})" if cc and cc != str(c) else "")
            hint = who(b, h) or note[:60]
            if hint:
                detail += f" [{hint}]"
        else:
            working.append(mirror)
        line("OK" if code == 200 else "BLOCKED", what, detail)
    for reg in ("quay.io", "ghcr.io", "public.ecr.aws"):
        reach(f"https://{reg}/v2/", reg, ok=lambda c: c in (200, 401))

    print(" company mirrors (hosts named in this machine's package settings):")
    hosts = discover()
    if not hosts:
        line("NONE", "found", "no company package mirror in uv/pip/conda/npm/docker/apt settings or environment")
    for host, e in list(hosts.items())[:6]:
        cand, notes = docker_candidates(host, e["urls"])
        line("FOUND", host, f"from {', '.join(e['sources'][:3])}" + (f"; {'; '.join(notes)}" if notes else ""))
        for m in cand:
            code, note = check_manifest(m, image, env_creds=True)
            if code == 200:
                line("OK", "  task image", f"IMAGE_MIRROR={m}")
                working.append(m)
            elif code in (401, 403) and m == host:
                line("LOGIN?", "  task image", f"{m} -> {code}: needs a login; set DRW_REGISTRY_USER and DRW_REGISTRY_PASSWORD "
                     "(your user and an API key) in office/secrets.env and rerun check")
        if not any(w in cand for w in working):
            line("INFO", "  task image", f"not served by the {len(cand)} Docker path(s) tried on {host}")

    print(" downloads:")
    reach("https://pypi.org/simple/udocker/", "pypi.org")
    reach("https://files.pythonhosted.org/", "files.pythonhosted.org", ok=lambda c: c and c < 500 and c != 403)
    reach("https://github.com/ggml-org/llama.cpp", "github.com")
    reach("https://objects.githubusercontent.com/", "github downloads", ok=lambda c: c and c < 500 and c != 403)
    reach("https://release-assets.githubusercontent.com/", "github release files", ok=lambda c: c and c < 500 and c != 403)
    reach("https://api.github.com/rate_limit", "api.github.com")
    reach("https://conda.anaconda.org/conda-forge/channeldata.json", "conda-forge")

    if "registry-1.docker.io" in working:
        print("task images: Docker Hub works")
    elif working:
        print(f"task images: Docker Hub blocked; set IMAGE_MIRROR={working[0]} in office/config.env")
    else:
        print("task images: NOT reachable from this machine. Ask infra for one of: (a) a registry that proxies "
              "Docker Hub (Artifactory/Nexus remote repository; then IMAGE_MIRROR=<host/repo>, plus "
              "DRW_REGISTRY_USER/DRW_REGISTRY_PASSWORD if it needs a login), or (b) access to registry-1.docker.io, "
              "auth.docker.io and production.cloudflare.docker.com")


if __name__ == "__main__":
    main()
