"""Score a patch on a SWE-rebench task inside its published Docker image.

The task metadata (nebius/SWE-rebench-leaderboard) gives the image, the test patch, the pytest
command and the FAIL_TO_PASS / PASS_TO_PASS test ids. A task is resolved when every
FAIL_TO_PASS and PASS_TO_PASS test passes after applying the model patch and the test patch.
This mirrors the SWE-bench harness for pytest-based tasks (all 860 leaderboard tasks use
`parse_log_pytest`).
"""
from __future__ import annotations

import re
import subprocess
import uuid

STATUS_RE = re.compile(r"^(PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)\s+(\S+)")
STATUS_RE2 = re.compile(r"^(\S+::\S+)\s+(PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)")


def parse_pytest(log: str) -> dict[str, str]:
    """Map test id -> status from `pytest -rA` output (both summary and verbose styles)."""
    out: dict[str, str] = {}
    for line in log.splitlines():
        line = line.strip()
        m = STATUS_RE.match(line)
        if m:
            status, test = m.group(1), m.group(2)
            out[test] = status
            continue
        m = STATUS_RE2.match(line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def _docker(*args, input_text=None, timeout=1800):
    return subprocess.run(["docker", *args], input=input_text, capture_output=True, text=True, timeout=timeout)


def evaluate(task: dict, model_patch: str, timeout: int = 1800) -> dict:
    """Apply `model_patch` and the task's test patch in a fresh container and run its tests."""
    name = f"drw-eval-{uuid.uuid4().hex[:10]}"
    image = task["docker_image"]
    r = _docker("run", "-d", "--name", name, "-w", "/testbed", image, "sleep", "infinity", timeout=600)
    if r.returncode != 0:
        return dict(resolved=False, error="container: " + r.stderr[-500:])
    try:
        applied = True
        if model_patch.strip():
            r = _docker("exec", "-i", name, "bash", "-lc",
                        "git apply --whitespace=nowarn - || patch -p1 --forward --fuzz=3",
                        input_text=model_patch if model_patch.endswith("\n") else model_patch + "\n")
            applied = r.returncode == 0
        if not applied:
            return dict(resolved=False, error="model patch did not apply", apply_log=r.stderr[-1000:])
        # test files touched by the test patch are reset first, as in the SWE-bench harness
        files = sorted(set(re.findall(r"^diff --git a/(\S+) b/", task["test_patch"], re.M)))
        if files:
            q = " ".join(f"'{f}'" for f in files)
            _docker("exec", name, "bash", "-lc",
                    f"for f in {q}; do git cat-file -e HEAD:\"$f\" 2>/dev/null && git checkout HEAD -- \"$f\" || rm -f \"$f\"; done")
        r = _docker("exec", "-i", name, "bash", "-lc", "git apply --whitespace=nowarn -",
                    input_text=task["test_patch"] if task["test_patch"].endswith("\n") else task["test_patch"] + "\n")
        if r.returncode != 0:
            return dict(resolved=False, error="test patch did not apply", apply_log=r.stderr[-1000:])
        cmd = task["install_config"]["test_cmd"]
        r = _docker("exec", name, "bash", "-lc", f"source /opt/conda/bin/activate testbed 2>/dev/null; {cmd}",
                    timeout=timeout)
        status = parse_pytest(r.stdout + "\n" + r.stderr)
        f2p, p2p = list(task["FAIL_TO_PASS"]), list(task["PASS_TO_PASS"])
        ok = lambda t: status.get(t) in ("PASSED", "XFAIL")  # noqa: E731
        f2p_ok, p2p_ok = sum(map(ok, f2p)), sum(map(ok, p2p))
        return dict(resolved=f2p_ok == len(f2p) and p2p_ok == len(p2p),
                    f2p_passed=f2p_ok, f2p_total=len(f2p), p2p_passed=p2p_ok, p2p_total=len(p2p),
                    n_parsed=len(status))
    finally:
        _docker("rm", "-f", name, timeout=120)
