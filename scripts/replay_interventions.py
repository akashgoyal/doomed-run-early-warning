"""Offline replay of the waste-aware interventions on recorded SWE-rebench runs.

For each recorded run (test-split tasks), label the steps with the offline detectors, then ask
`drw.interventions.decide` what the model would have been shown at each step. Report, per config:
- share of steps where each intervention fires;
- context-only saving: characters removed from observations, carried into every later model call,
  as a share of all input characters the run sent. This assumes the agent acts the same
  afterwards, so it is an estimate of the direct effect only; the live experiment measures the rest.

The detectors are causal, so labelling the full run at once gives the same flags as labelling
online step by step (checked on a sample with --check).

Usage: uv run python scripts/replay_interventions.py data/raw_rebench results [--check]
"""
import glob
import json
import os
import sys
from multiprocessing import Pool

import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from analyze import split_of  # noqa: E402
from drw.interventions import WasteTracker, decide  # noqa: E402
from drw.rebench import steps_from_rebench  # noqa: E402
from drw.waste import label_run  # noqa: E402

ON = {"exact_repeat", "redundant_view", "repeated_error"}
KINDS = ["exact_repeat", "redundant_view", "repeated_error"]


def replay(row, check=False):
    steps = label_run(steps_from_rebench(json.loads(row["trajectory"])))
    if check:  # online labelling must equal offline labelling
        online = []
        for k in range(len(steps)):
            pre = [{kk: v for kk, v in st.items() if not kk.startswith("w_") and kk not in ("kind", "wasted", "waste_primary", "state")}
                   for st in steps[:k + 1]]
            online.append(label_run(pre)[-1]["wasted"])
        assert online == [s["wasted"] for s in steps], row["trajectory_id"]
    tr = WasteTracker()
    tr.steps = steps
    n = len(steps)
    fired = {k: 0 for k in KINDS}
    saved = 0.0
    for i, s in enumerate(steps):
        if not s.get("obs") or s["cmd"] is None:
            continue
        text, kind = decide(tr, i, s["obs"], ON)
        if kind:
            fired[kind] += 1
            saved += (len(s["obs"]) - len(text)) * (n - i - 1)
    total_in = sum(s["prompt_chars"] for s in steps) or 1
    return dict(trajectory_id=row["trajectory_id"], agent_config_id=row["agent_config_id"], resolved=int(row["resolved"]),
                n_steps=n, input_chars=total_in, saved_input_chars=saved, **{f"n_{k}": v for k, v in fired.items()})


def main(raw, out, check=False):
    rows = []
    for f in sorted(glob.glob(os.path.join(raw, "py-*.parquet"))):
        df = pd.read_parquet(f, columns=["trajectory_id", "instance_id", "agent_config_id", "scaffold", "resolved", "trajectory"])
        df = df[(df.scaffold == "swelike-py") & (df.instance_id.map(split_of) == "test")]
        rows += df.to_dict("records")
    if check:
        for r in rows[:: max(1, len(rows) // 40)]:
            replay(r, check=True)
        print("online == offline labels on", len(rows[:: max(1, len(rows) // 40)]), "runs")
    with Pool(3) as p:
        res = pd.DataFrame(p.map(replay, rows, chunksize=20))
    g = res.groupby("agent_config_id")
    per = pd.DataFrame({
        "runs": g.size(),
        "steps": g.n_steps.sum(),
        **{f"pct_steps_{k}": 100 * g[f"n_{k}"].sum() / g.n_steps.sum() for k in KINDS},
        "pct_input_saved": 100 * g.saved_input_chars.sum() / g.input_chars.sum(),
        "pct_input_saved_median_run": 100 * g.apply(lambda d: (d.saved_input_chars / d.input_chars).median(), include_groups=False),
    }).round(3).sort_values("pct_input_saved", ascending=False)
    per.to_csv(os.path.join(out, "intervention_replay_per_config.csv"))
    summ = dict(runs=len(res), steps=int(res.n_steps.sum()),
                pct_steps_intervened={k: round(100 * res[f"n_{k}"].sum() / res.n_steps.sum(), 3) for k in KINDS},
                pct_input_saved_pooled=round(100 * res.saved_input_chars.sum() / res.input_chars.sum(), 3),
                pct_input_saved_by_config_median=round(float(per.pct_input_saved.median()), 3),
                pct_input_saved_by_config_range=[round(float(per.pct_input_saved.min()), 3), round(float(per.pct_input_saved.max()), 3)])
    json.dump(summ, open(os.path.join(out, "intervention_replay.json"), "w"), indent=1)
    print(json.dumps(summ, indent=1))
    print(per.to_string())


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], "--check" in sys.argv)
