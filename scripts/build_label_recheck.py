"""Full-context packets for a second, independent label pass over both audit samples.

The first two audits showed each item through a 4-step window plus lookups (the first audit then
had a full-context review of disputed items only). Here every item gets the whole run up to and
including the step, so the labeller can see every earlier read, edit and error. Detector flags,
strata and earlier labels are not included. Items keep their ids (L*** and C***) and are shuffled
together into chunks with a fixed seed.

For each earlier step the packet shows the command and the start of its output. Steps whose
output shares >=30% of lines with the labelled step's output, or that ran the identical command,
are shown with a longer output so repeated information is visible.

Usage: uv run python scripts/build_label_recheck.py data/raw data/raw_rebench results/labelling_recheck
"""
import glob
import json
import os
import random
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from drw.cli import steps_from_cli  # noqa: E402
from drw.parse import load_traj, steps_from_messages  # noqa: E402
from drw.rebench import steps_from_rebench  # noqa: E402
from drw.waste import _lines, label_run, norm_obs  # noqa: E402

SEED = 23
N_CHUNKS = 20
ROOT = os.path.join(os.path.dirname(__file__), "..", "results")


def clip(s, n):
    s = s or ""
    return s if len(s) <= n else s[: n // 2] + f" [... {len(s) - n} chars cut ...] " + s[-n // 2:]


class Raw:
    def __init__(self, raw_swe, raw_reb):
        self.raw_swe, self.raw_reb = raw_swe, raw_reb
        self.index = {}
        for f in sorted(glob.glob(os.path.join(raw_reb, "*.parquet"))):
            for t in pd.read_parquet(f, columns=["trajectory_id"]).trajectory_id:
                self.index[t] = f

    def steps(self, bench, run):
        if bench == "swebench":
            sub, iid = run.split("/")
            return label_run(steps_from_messages(load_traj(os.path.join(self.raw_swe, sub, "trajs", iid, iid + ".traj.json"))["messages"]))
        tid = run.rsplit("/", 1)[1]
        df = pd.read_parquet(self.index[tid], columns=["trajectory_id", "scaffold", "trajectory"], filters=[("trajectory_id", "==", tid)])
        tr, sc = json.loads(df.trajectory.iloc[0]), df.scaffold.iloc[0]
        return label_run(steps_from_cli(tr, sc) if bench == "cli" else steps_from_rebench(tr))


def packet(i, steps, k):
    s = steps[k]
    cur = set(l for l in _lines(norm_obs(s["obs"] or "")) if l.strip())
    out = [f"=== ITEM {i} ===", f"Run has {len(steps)} steps; label step {k}.", "", "### Earlier steps"]
    for j in range(k):
        p = steps[j]
        prev = set(l for l in _lines(norm_obs(p["obs"] or "")) if l.strip())
        ov = len(cur & prev) / len(cur) if cur else 0
        same = bool(p["cmd"]) and p["cmd"] == s["cmd"]
        long = ov >= 0.3 or same
        tag = f" (shares {ov:.0%} of the labelled step's output lines{'; same command' if same else ''})" if long else ""
        out.append(f"- [{j}] {p['kind']}{tag}: `{clip(p['cmd'] or '<no valid action>', 300 if long else 160)}`"
                   f" -> {clip(p['obs'], 700 if long else 140)!r}")
    out += ["", f"### Step {k} (label this one)", f"kind: {s['kind']}",
            f"command:\n```\n{clip(s['cmd'] or '<no valid action>', 2000)}\n```",
            f"output:\n```\n{clip(s['obs'], 2500)}\n```", ""]
    return "\n".join(out)


def main(raw_swe, raw_reb, out):
    os.makedirs(out, exist_ok=True)
    raw = Raw(raw_swe, raw_reb)
    items = []
    for sub in ["labelling", "labelling_cli"]:
        for i, k in json.load(open(os.path.join(ROOT, sub, "key.json")))["key"].items():
            items.append((i, k["bench"], k["run"], k["step"]))
    random.Random(SEED).shuffle(items)
    chunks = [items[c::N_CHUNKS] for c in range(N_CHUNKS)]
    for c, ch in enumerate(chunks):
        parts = []
        for i, bench, run, step in ch:
            parts.append(packet(i, raw.steps(bench, run), step))
        open(os.path.join(out, f"chunk_{c:02d}.md"), "w").write("\n\n".join(parts))
        print(c, len(ch), "items", sum(len(p) for p in parts) // 1000, "kB", flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:4])
