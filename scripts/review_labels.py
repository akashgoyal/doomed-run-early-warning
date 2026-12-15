"""Second-pass review of the blind labels: reload each disputed run in full and print
evidence the 4-step labelling window could hide (earlier outputs that already
contained this step's lines, edits since, earlier identical commands and their outputs).

Usage: uv run python scripts/review_labels.py data/raw data/raw_rebench L043 L112 ...
"""
import glob
import json
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from drw.parse import load_traj, steps_from_messages  # noqa: E402
from drw.rebench import steps_from_rebench  # noqa: E402
from drw.waste import _lines, label_run, norm_obs  # noqa: E402

D = os.path.join(os.path.dirname(__file__), "..", "results", "labelling")


def load_run(raw_swe, raw_reb, bench, run):
    if bench == "swebench":
        sub, iid = run.split("/")
        return label_run(steps_from_messages(load_traj(os.path.join(raw_swe, sub, "trajs", iid, iid + ".traj.json"))["messages"]))
    tid = run.rsplit("/", 1)[1]
    for f in sorted(glob.glob(os.path.join(raw_reb, "py-*.parquet"))):
        ids = pd.read_parquet(f, columns=["trajectory_id"]).trajectory_id
        if (ids == tid).any():
            df = pd.read_parquet(f, columns=["trajectory_id", "trajectory"], filters=[("trajectory_id", "==", tid)])
            return label_run(steps_from_rebench(json.loads(df.trajectory.iloc[0])))
    raise KeyError(run)


def evidence(steps, k):
    s = steps[k]
    cur = [l for l in _lines(norm_obs(s["obs"] or "")) if l.strip()]
    out = [f"NOW [{k}] kind={s['kind']} cmd={(s['cmd'] or '<none>')[:200]!r}",
           f"  out lines={len(cur)} first={(s['obs'] or '')[:200]!r}"]
    last_edit = max([j for j in range(k) if steps[j]["kind"] == "edit"], default=None)
    out.append(f"  last edit before: step {last_edit}" + (f" cmd={steps[last_edit]['cmd'][:120]!r}" if last_edit is not None else ""))
    cs = set(cur)
    for j in range(k):
        p = steps[j]
        prev = set(l for l in _lines(norm_obs(p["obs"] or "")) if l.strip())
        ov = len(cs & prev) / len(cs) if cs else 0
        same = p["cmd"] == s["cmd"] and p["cmd"]
        if ov >= 0.3 or same:
            out.append(f"  [{j}] overlap={ov:.2f} same_cmd={bool(same)} kind={p['kind']} cmd={(p['cmd'] or '<none>')[:140]!r}")
    return "\n".join(out)


def main(raw_swe, raw_reb, ids):
    key = json.load(open(os.path.join(D, "key.json")))["key"]
    labs = {j["id"]: j for j in map(json.loads, open(os.path.join(D, "labels.jsonl")))}
    for i in ids:
        k = key[i]
        print(f"===== {i} {k['bench']} {k['stratum']} label={labs[i]['wasted']} ({labs[i]['reason']})")
        steps = load_run(raw_swe, raw_reb, k["bench"], k["run"])
        print(evidence(steps, k["step"]))




def scan_unflagged(raw_swe, raw_reb):
    """For every unflagged item labelled 'no', report max earlier-output overlap (>=0.8 listed)."""
    key = json.load(open(os.path.join(D, "key.json")))["key"]
    labs = {j["id"]: j for j in map(json.loads, open(os.path.join(D, "labels.jsonl")))}
    for i, k in sorted(key.items()):
        if k["stratum"] != "unflagged" or labs[i]["wasted"] != "no":
            continue
        steps = load_run(raw_swe, raw_reb, k["bench"], k["run"])
        s = steps[k["step"]]
        cs = set(l for l in _lines(norm_obs(s["obs"] or "")) if l.strip())
        if len(cs) < 3:
            continue
        best = max(((len(cs & set(l for l in _lines(norm_obs(p["obs"] or "")) if l.strip())) / len(cs), j)
                    for j, p in enumerate(steps[:k["step"]])), default=(0, None))
        if best[0] >= 0.8:
            edits = [j for j in range(best[1] + 1, k["step"]) if steps[j]["kind"] == "edit"]
            print(f"{i} kind={s['kind']} overlap={best[0]:.2f} with step {best[1]}; edits between={edits} cmd={(s['cmd'] or '')[:90]!r}")


if __name__ == "__main__":
    if sys.argv[3:] == ["--scan"]:
        scan_unflagged(sys.argv[1], sys.argv[2])
    else:
        main(sys.argv[1], sys.argv[2], sys.argv[3:])
