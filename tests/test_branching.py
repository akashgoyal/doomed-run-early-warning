"""E3 BranchAgent on a local shell: state replay, fidelity, format-error replay, call accounting."""
import json
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import minisweagent  # noqa: E402
from minisweagent.environments.local import LocalEnvironment  # noqa: E402
from minisweagent.exceptions import FormatError  # noqa: E402
from minisweagent.models.test_models import DeterministicModel, make_output  # noqa: E402

from drw.branching import BranchAgent, call_units, mask, prefix_waste  # noqa: E402
from drw.interventions import WasteAwareAgent  # noqa: E402

CFG = yaml.safe_load((Path(minisweagent.__file__).parent / "config" / "benchmarks" / "swebench.yaml").read_text())


class Model(DeterministicModel):
    def serialize(self) -> dict:  # the scripted outputs hold exception objects
        return {}


def fe():
    return {"raise": FormatError({"role": "user", "content": "format error", "extra": {"interrupt_type": "FormatError"}})}


def submit():
    return make_output("done", [{"command": "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT && cat f.txt"}])


def agent(cls, outputs, cwd, **kw):
    model = Model(outputs=outputs, model_name="t", cost_per_call=0.0)
    env = LocalEnvironment(cwd=str(cwd), timeout=10)
    return cls(model, env, **{**CFG["agent"], "arm": "control", "cost_limit": 0, **kw})


def record(tmp_path):
    d = tmp_path / "rec"
    d.mkdir()
    outs = [make_output("a", [{"command": "echo hi > f.txt && echo written"}]),
            make_output("b", [{"command": "echo hi > f.txt && echo written"}]),
            make_output("c", [{"raise": fe()["raise"]}]),
            make_output("d", [{"raise": fe()["raise"]}]),
            make_output("e", [{"command": "cat f.txt"}]),
            submit()]
    a = agent(WasteAwareAgent, outs, d)
    info = a.run("task text")
    assert info["exit_status"] == "Submitted"
    return json.loads(json.dumps(a.messages, default=str))


def test_units_and_prefix_waste(tmp_path):
    rec = record(tmp_path)
    u = call_units(rec)
    assert [x["kind"] for x in u] == ["assistant", "assistant", "format_error", "format_error", "assistant", "assistant"]
    p2, p4 = prefix_waste(rec, 2), prefix_waste(rec, 4)
    assert p2["prefix_steps"] == 2 and p4["prefix_steps"] == 4
    assert p4["prefix_wasted"] - p2["prefix_wasted"] == 2  # the two format errors


def test_branch_replays_state_and_continues(tmp_path):
    rec = record(tmp_path)
    work = tmp_path / "branch"
    work.mkdir()
    b = agent(BranchAgent, [make_output("x", [{"command": "cat f.txt"}]), submit()], work, recorded=rec, k=2)
    info = b.run("task text")
    assert info["exit_status"] == "Submitted" and info["submission"].strip() == "hi"  # file written by the replay
    assert b.faithful and b.fidelity["commands"] == 2 and b.n_calls == 4
    replayed = [m for m in b.messages if (m.get("extra") or {}).get("replayed")]
    assert len(replayed) == 4  # 2 assistant + 2 recorded observations


def test_format_error_replay_counts_toward_exit(tmp_path):
    rec = record(tmp_path)
    work = tmp_path / "branch2"
    work.mkdir()
    # k=4 ends on two format errors in a row; one more in the branch ends the run (limit 3)
    b = agent(BranchAgent, [make_output("y", [{"raise": fe()["raise"]}])], work, recorded=rec, k=4)
    info = b.run("task text")
    assert info["exit_status"] == "RepeatedFormatError" and b.n_calls == 5


def test_unfaithful_detected(tmp_path):
    rec = record(tmp_path)
    for m in rec:
        if "raw_output" in (m.get("extra") or {}):
            m["extra"]["raw_output"] = "different"
            break
    work = tmp_path / "branch3"
    work.mkdir()
    b = agent(BranchAgent, [submit()], work, recorded=rec, k=1)
    b.run("task text")
    assert not b.faithful and b.fidelity["first_mismatch"]["call"] == 1
    fm = b.fidelity["first_mismatch"]; assert fm["rec"] != fm["new"] and fm["diff_line"] is not None


def test_mask():
    assert mask("took 0.31s in /tmp/tmpab12x at deadbeef1") == mask("took 12.5s in /tmp/tmpzz99q at 0123abcd9")
    assert mask("a") != mask("b")


def test_too_short_source(tmp_path):
    rec = record(tmp_path)
    b = agent(BranchAgent, [submit()], tmp_path, recorded=rec, k=10)
    with pytest.raises(ValueError):
        b.run("task text")


def test_read_only_and_state_faithful():
    from drw.branching import read_only, state_faithful
    assert read_only('grep -R "page_size" -n .. | head') and read_only("nl -ba a.py | sed -n '1,9p'")
    assert not read_only("sed -i 's/a/b/' a.py") and not read_only("echo x > a.py") and not read_only("pytest -q")
    rec = [{"role": "system", "content": "s"}, {"role": "user", "content": "t"},
           {"role": "assistant", "content": "", "extra": {"actions": [{"command": "grep -R x . | head"}]}},
           {"role": "user", "content": "o", "extra": {"raw_output": "a"}},
           {"role": "assistant", "content": "", "extra": {"actions": [{"command": "python fix.py"}]}},
           {"role": "user", "content": "o", "extra": {"raw_output": "b"}}]
    f = dict(k=2, calls_replayed=2, header_matches=True, mismatches=1, mismatch_list=[dict(call=1, command=0)])
    assert state_faithful(rec, f) is True
    assert state_faithful(rec, {**f, "mismatches": 2, "mismatch_list": [dict(call=1, command=0), dict(call=2, command=0)]}) is False
    old = {k: v for k, v in f.items() if k != "mismatch_list"}
    assert state_faithful(rec, {**old, "first_mismatch": dict(call=1, command=0)}) is True     # one mismatch: fully known
    assert state_faithful(rec, {**old, "mismatches": 2, "first_mismatch": dict(call=1, command=0)}) is None
