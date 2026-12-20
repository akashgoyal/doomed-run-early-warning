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


def evaluate(task: dict, model_patch: str, timeout: int = 1800) -> dict:
    """Apply `model_patch` and the task's test patch in a fresh sandbox (Docker or udocker) and run its tests."""
    from drw.sandbox import Session

    try:
        s = Session(task["docker_image"], cwd="/testbed", prefix="drw-eval-", start_timeout=1800)
    except Exception as e:  # noqa: BLE001
        return dict(resolved=False, error="container: " + str(e)[-500:])
    with s:
        applied = True
        if model_patch.strip():
            r = s.exec("git apply --whitespace=nowarn - || patch -p1 --forward --fuzz=3",
                       input_text=model_patch if model_patch.endswith("\n") else model_patch + "\n", timeout=600)
            applied = r.returncode == 0
        if not applied:
            return dict(resolved=False, error="model patch did not apply", apply_log=r.stderr[-1000:])
        # test files touched by the test patch are reset first, as in the SWE-bench harness
        files = sorted(set(re.findall(r"^diff --git a/(\S+) b/", task["test_patch"], re.M)))
        if files:
            q = " ".join(f"'{f}'" for f in files)
            s.exec(f"for f in {q}; do git cat-file -e HEAD:\"$f\" 2>/dev/null && git checkout HEAD -- \"$f\" || rm -f \"$f\"; done",
                   timeout=600)
        r = s.exec("git apply --whitespace=nowarn -",
                   input_text=task["test_patch"] if task["test_patch"].endswith("\n") else task["test_patch"] + "\n", timeout=600)
        if r.returncode != 0:
            return dict(resolved=False, error="test patch did not apply", apply_log=r.stderr[-1000:])
        cmd = task["install_config"]["test_cmd"]
        try:
            r = s.exec(f"source /opt/conda/bin/activate testbed 2>/dev/null; {cmd}", timeout=timeout)
            log = r.stdout + "\n" + r.stderr
        except subprocess.TimeoutExpired as e:
            log = (e.output or "") + "\n" + (e.stderr or "")
        status = parse_pytest(log)
        f2p, p2p = list(task["FAIL_TO_PASS"]), list(task["PASS_TO_PASS"])
        ok = lambda t: status.get(t) in ("PASSED", "XFAIL")  # noqa: E731
        f2p_ok, p2p_ok = sum(map(ok, f2p)), sum(map(ok, p2p))
        return dict(resolved=f2p_ok == len(f2p) and p2p_ok == len(p2p),
                    f2p_passed=f2p_ok, f2p_total=len(f2p), p2p_passed=p2p_ok, p2p_total=len(p2p),
                    n_parsed=len(status))
