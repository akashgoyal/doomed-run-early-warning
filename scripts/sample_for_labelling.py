"""Draw a stratified, blind sample of agent steps for manual waste labelling.

Writes results/labelling/items.md (what the labeller sees: context + step, no flags),
results/labelling/items.jsonl (same, machine-readable) and results/labelling/key.json
(detector flags + sampling stratum, not shown to the labeller).

Usage: uv run python scripts/sample_for_labelling.py data/raw data/raw_rebench results/labelling
"""
import glob
import json
import os
import random
import sys

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from drw.parse import load_traj, steps_from_messages  # noqa: E402
from drw.rebench import steps_from_rebench  # noqa: E402
from drw.waste import WASTE_ORDER, label_run  # noqa: E402

SEED = 7
PER_TYPE = 10  # per waste type per benchmark -> 20 per type in total
UNFLAGGED = 60  # per benchmark -> 120 in total
EXCLUDE = ("mini-v0.0.0", "20260219_mini-v2.0.0_gpt-5-2-codex", "toolcall", "20251125_gpt-5.1")


def clip(s, n):
    s = (s or "").strip()
    return s if len(s) <= n else s[: n // 2] + " [...] " + s[-n // 2:]


PATH_RE = __import__("re").compile(r"[\w./-]+\.(?:py|cfg|toml|txt|rst|md|json|yaml|yml|ini|c|h|js|ts)")


def render(steps, k):
    """Context a labeller needs: the 4 previous steps, the current step, plus neutral lookups
    (earlier runs of the identical command, earlier commands on the same file). No detector output."""
    ctx = []
    for j in range(max(0, k - 4), k):
        p = steps[j]
        ctx.append(dict(step=j, cmd=clip(p["cmd"] or "<no valid action>", 100), out=clip(p["obs"], 110)))
    s = steps[k]
    same = [j for j in range(0, max(0, k - 4)) if steps[j]["cmd"] and steps[j]["cmd"] == s["cmd"]]
    lookups = []
    if same:
        j = same[-1]
        lookups.append(f"identical command earlier at steps {same[-5:]}; latest output there: {clip(steps[j]['obs'], 160)!r}")
    paths = set(PATH_RE.findall(s["cmd"] or ""))
    if paths:
        hits = [j for j in range(0, max(0, k - 4)) if steps[j]["cmd"] and paths & set(PATH_RE.findall(steps[j]["cmd"]))]
        if hits:
            lookups.append("earlier commands on the same file: " + "; ".join(
                f"[{j}] {clip(steps[j]['cmd'], 70)}" for j in hits[-3:]))
    return dict(context=ctx, step=k, cmd=clip(s["cmd"] or "<no valid action>", 260), out=clip(s["obs"], 380),
                edits_so_far=sum(1 for p in steps[:k] if p["kind"] == "edit"), lookups=lookups)


def collect(runs_iter, bench, rng):
    flagged = {w: [] for w in WASTE_ORDER}
    unflagged = []
    for run_id, steps in runs_iter:
        for k, s in enumerate(steps):
            if s.get("is_last") and s["kind"] == "submit":
                continue
            item = (bench, run_id, k)
            if s["wasted"]:
                flagged[s["waste_primary"]].append((item, steps, s))
            else:
                unflagged.append((item, steps, s))
    picked = []
    for w, lst in flagged.items():
        rng.shuffle(lst)
        picked += [(x, "flagged:" + w) for x in lst[:PER_TYPE]]
    rng.shuffle(unflagged)
    picked += [(x, "unflagged") for x in unflagged[:UNFLAGGED]]
    return picked, {w: len(v) for w, v in flagged.items()}, len(unflagged)


def swebench_runs(raw, rng, n_runs=400):
    ps = [p for p in glob.glob(os.path.join(raw, "*", "trajs", "*", "*.traj.json")) if not any(e in p for e in EXCLUDE)]
    rng.shuffle(ps)
    for p in ps[:n_runs]:
        yield p.split("/")[-4] + "/" + p.split("/")[-2], label_run(steps_from_messages(load_traj(p)["messages"]))


def rebench_runs(raw, rng, n_runs=400):
    fs = sorted(glob.glob(os.path.join(raw, "py-*.parquet")))
    rows = []
    for f in rng.sample(fs, 8):
        df = pd.read_parquet(f, columns=["trajectory_id", "agent_config_id", "scaffold", "trajectory"])
        rows += df[df.scaffold == "swelike-py"].to_dict("records")
    rng.shuffle(rows)
    for r in rows[:n_runs]:
        yield r["agent_config_id"] + "/" + r["trajectory_id"], label_run(steps_from_rebench(json.loads(r["trajectory"])))


def main(raw_swe, raw_reb, out):
    rng = random.Random(SEED)
    os.makedirs(out, exist_ok=True)
    a, fa, ua = collect(swebench_runs(raw_swe, rng), "swebench", rng)
    b, fb, ub = collect(rebench_runs(raw_reb, rng), "rebench", rng)
    picked = a + b
    rng.shuffle(picked)
    items, key = [], {}
    for i, ((item, steps, s), stratum) in enumerate(picked):
        iid = f"L{i:03d}"
        items.append(dict(id=iid, **render(steps, item[2])))
        key[iid] = dict(bench=item[0], run=item[1], step=item[2], stratum=stratum, kind=s["kind"],
                        flags={w: bool(s[f"w_{w}"]) for w in WASTE_ORDER})
    with open(os.path.join(out, "items.jsonl"), "w") as f:
        for it in items:
            f.write(json.dumps(it) + "\n")
    json.dump(dict(key=key, pool_sizes=dict(swebench=dict(flagged=fa, unflagged=ua), rebench=dict(flagged=fb, unflagged=ub))),
              open(os.path.join(out, "key.json"), "w"), indent=1)
    with open(os.path.join(out, "items.md"), "w") as f:
        for it in items:
            f.write(f"### {it['id']} (step {it['step']}, edits so far: {it['edits_so_far']})\n")
            for c in it["context"]:
                f.write(f"- [{c['step']}] `{c['cmd']}` -> {c['out']!r}\n")
            for lk in it["lookups"]:
                f.write(f"- (lookup) {lk}\n")
            f.write(f"- **NOW** `{it['cmd']}`\n- **OUT** {it['out']!r}\n\n")
    print(len(items), "items")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
