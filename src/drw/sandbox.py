"""Where task commands run: Docker, or udocker when there is no Docker daemon (a locked-down pod).

udocker runs the same task images without a daemon and without root. It downloads the image layers
from the registry, unpacks them into a folder and runs each command with PRoot, which makes that
folder look like `/` to the command. Files persist in the folder between commands, as in a running
container; every job gets its own folder, made from the image and deleted at the end.

Choose with DRW_SANDBOX=docker|udocker. The default is docker if `docker info` works, else udocker.
udocker settings: UDOCKER_DIR (where layers and container folders go; default ~/.udocker; put it on
the large disk), UDOCKER_DEFAULT_EXECUTION_MODE (P1 by default; P2 if seccomp gives trouble).
udocker refuses to run as root; run as a normal user.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import time
import uuid
from functools import lru_cache
from typing import Any


@lru_cache(maxsize=1)
def backend() -> str:
    b = os.environ.get("DRW_SANDBOX", "").strip().lower()
    if b in ("docker", "udocker"):
        return b
    if shutil.which("docker") and subprocess.run(["docker", "info"], capture_output=True).returncode == 0:
        return "docker"
    return "udocker"


def _udocker() -> list[str]:
    exe = os.environ.get("UDOCKER_BIN") or shutil.which("udocker") or "udocker"
    return [exe, "--quiet"]


def _run(cmd: list[str], *, input_text: str | None = None, timeout: float | None = None) -> subprocess.CompletedProcess:
    """subprocess.run that kills the whole process group on timeout (PRoot leaves children otherwise)."""
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                         errors="replace", start_new_session=True)
    try:
        out, err = p.communicate(input_text, timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        out, err = p.communicate()
        raise subprocess.TimeoutExpired(cmd, timeout, output=out, stderr=err) from None
    return subprocess.CompletedProcess(cmd, p.returncode, out, err)


# ---------------------------------------------------------------- images

def have_image(image: str) -> bool:
    if backend() == "docker":
        return subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode == 0
    return subprocess.run([*_udocker(), "inspect", image], capture_output=True).returncode == 0


def pull_image(image: str) -> tuple[bool, str]:
    """Pull `image`. With DRW_IMAGE_MIRROR=<host[/path]> (a registry that proxies Docker Hub, e.g.
    mirror.gcr.io or a company Artifactory), pull <mirror>/<image> and tag it as `image`."""
    mirror = os.environ.get("DRW_IMAGE_MIRROR", "").strip().rstrip("/")
    tool = ["docker"] if backend() == "docker" else _udocker()
    if not mirror:
        r = subprocess.run([*tool, "pull", *(["-q"] if backend() == "docker" else []), image], capture_output=True, text=True)
        return r.returncode == 0 and have_image(image), (r.stderr or r.stdout)[-300:]
    # our own registry client (udocker's cannot log in to every mirror), then load under the original name
    from drw.registry_pull import pull_to_tar
    where = os.environ.get("UDOCKER_DIR") if backend() == "udocker" else None
    where = where or os.environ.get("TMPDIR") or "/tmp"
    os.makedirs(where, exist_ok=True)
    tar = os.path.join(where, f"drw-pull-{uuid.uuid4().hex[:8]}.tar")
    try:
        pull_to_tar(mirror, image, tar, log=lambda *a: None)
        r = subprocess.run([*tool, "load", "-i", tar], capture_output=True, text=True)
        return r.returncode == 0 and have_image(image), (r.stderr or r.stdout)[-300:]
    except Exception as e:  # noqa: BLE001
        return False, f"pull from {mirror} failed: {e}"[-300:]
    finally:
        if os.path.exists(tar):
            os.remove(tar)


def remove_image(image: str):
    cmd = ["docker", "rmi", "-f", image] if backend() == "docker" else [*_udocker(), "rmi", "-f", image]
    subprocess.run(cmd, capture_output=True)


# ---------------------------------------------------------------- containers

PREFIXES = ("minisweagent-", "drw-eval-", "drw-job-")


def cleanup_stale() -> int:
    """Remove sandboxes left by a run that was killed. Returns how many were removed."""
    if backend() == "docker":
        out = subprocess.run(["docker", "ps", "-a", "--format", "{{.ID}} {{.Names}} {{.Image}}"],
                             capture_output=True, text=True).stdout
        stale = [l.split()[0] for l in out.splitlines()
                 if l.split()[1].startswith(PREFIXES) or l.split()[2].startswith("swerebench/sweb.eval")]
        if stale:
            subprocess.run(["docker", "rm", "-f", *stale], capture_output=True)
        return len(stale)
    out = subprocess.run([*_udocker(), "ps"], capture_output=True, text=True).stdout
    stale = []
    for line in out.splitlines()[1:]:
        f = line.split()
        names = line[line.find("[") + 1: line.find("]")] if "[" in line else ""
        if f and any(n.strip(" '").startswith(PREFIXES) for n in names.split(",")):
            stale.append(f[0])
    for cid in stale:
        subprocess.run([*_udocker(), "rm", "-f", cid], capture_output=True)
    return len(stale)


class Session:
    """One fresh sandbox from an image; commands share its files until close()."""

    def __init__(self, image: str, cwd: str = "/", prefix: str = "drw-job-", start_timeout: float = 1800):
        self.image, self.cwd, self.name = image, cwd, f"{prefix}{uuid.uuid4().hex[:10]}"
        self.kind = backend()
        if self.kind == "docker":
            r = _run(["docker", "run", "-d", "--name", self.name, "-w", cwd, image, "sleep", "infinity"], timeout=start_timeout)
        else:
            r = _run([*_udocker(), "create", f"--name={self.name}", image], timeout=start_timeout)
        if r.returncode != 0:
            self.name = None
            raise RuntimeError(f"sandbox start failed ({self.kind}): {(r.stderr or r.stdout)[-400:]}")

    def exec(self, command: str, *, input_text: str | None = None, timeout: float | None = None,
             cwd: str | None = None, env: dict[str, str] | None = None,
             interpreter: list[str] | None = None) -> subprocess.CompletedProcess:
        interpreter = interpreter or ["bash", "-lc"]
        envargs = [a for k, v in (env or {}).items() for a in ("-e", f"{k}={v}")]
        if self.kind == "docker":
            cmd = ["docker", "exec", *(["-i"] if input_text is not None else []), "-w", cwd or self.cwd, *envargs,
                   self.name, *interpreter, command]
        else:
            cmd = [*_udocker(), "run", "--nobanner", "-w", cwd or self.cwd, *envargs, self.name, *interpreter, command]
        return _run(cmd, input_text=input_text, timeout=timeout)

    def close(self):
        if self.name:
            cmd = ["docker", "rm", "-f", self.name] if self.kind == "docker" else [*_udocker(), "rm", "-f", self.name]
            subprocess.run(cmd, capture_output=True, timeout=600)
            self.name = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


# ---------------------------------------------------------------- mini-swe-agent environment

def make_agent_env(image: str, **cfg):
    """A mini-swe-agent environment for `image` on the chosen backend (same config keys as Docker)."""
    from minisweagent.environments.docker import DockerEnvironment, DockerEnvironmentConfig

    if backend() == "docker":
        return DockerEnvironment(image=image, **cfg)

    class UdockerEnvironment(DockerEnvironment):
        """mini-swe-agent's Docker environment, with commands run through udocker instead."""

        def _start_container(self):
            self.session = Session(self.config.image, cwd=self.config.cwd, prefix="minisweagent-",
                                   start_timeout=max(self.config.pull_timeout, 1800))
            self.container_id = self.session.name

        def execute(self, action: dict, cwd: str = "", *, timeout: int | None = None) -> dict[str, Any]:
            env = {k: v for k in self.config.forward_env if (v := os.getenv(k)) is not None}
            env.update(self.config.env)
            try:
                r = self.session.exec(action.get("command", ""), cwd=cwd or self.config.cwd, env=env,
                                      timeout=timeout or self.config.timeout, interpreter=self.config.interpreter)
                output = {"output": r.stdout + r.stderr, "returncode": r.returncode, "exception_info": ""}
            except Exception as e:  # noqa: BLE001  same shape as DockerEnvironment
                raw = getattr(e, "output", None) or ""
                output = {"output": raw if isinstance(raw, str) else raw.decode("utf-8", "replace"), "returncode": -1,
                          "exception_info": f"An error occurred while executing the command: {e}",
                          "extra": {"exception_type": type(e).__name__, "exception": str(e)}}
            self._check_finished(output)
            return output

        def cleanup(self):
            if getattr(self, "session", None) is not None:
                self.session.close()

    return UdockerEnvironment(image=image, **cfg)


def selftest(image: str) -> dict:
    """Start a sandbox from a task image and run a few commands; for `office/start.sh check`."""
    t0 = time.time()
    res: dict[str, Any] = dict(backend=backend(), image=image)
    try:
        if not have_image(image):
            ok, err = pull_image(image)
            if not ok:
                return dict(res, ok=False, error=f"pull failed: {err}")
        res["pull_s"] = round(time.time() - t0, 1)
        t1 = time.time()
        with Session(image, cwd="/testbed") as s:
            res["start_s"] = round(time.time() - t1, 1)
            t2 = time.time()
            r = s.exec("source /opt/conda/bin/activate testbed 2>/dev/null; pwd; git rev-parse --short HEAD; "
                       "python -c 'import sys;print(sys.version.split()[0])'; echo x > /tmp/f && cat /tmp/f",
                       timeout=300)
            res["exec_s"] = round(time.time() - t2, 1)
            res["output"] = (r.stdout + r.stderr)[-400:]
            r2 = s.exec("cat /tmp/f", timeout=120)  # files persist between commands
            res["ok"] = r.returncode == 0 and "/testbed" in r.stdout and r2.stdout.strip() == "x"
    except Exception as e:  # noqa: BLE001
        res.update(ok=False, error=str(e)[-400:])
    return res


if __name__ == "__main__":
    import json
    import sys
    print(json.dumps(selftest(sys.argv[1]), indent=1))
