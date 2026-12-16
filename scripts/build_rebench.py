"""Build data/rebench_steps.parquet and data/rebench_runs.parquet from SWE-rebench
leaderboard trajectories (python_spring2026, common scaffold swelike-py only).

Usage: uv run python scripts/build_rebench.py data/raw_rebench data [py|ml]
  py (default): python_spring2026, scaffold swelike-py -> data/rebench_{steps,runs}.parquet
  ml:           multilingual_2026_07, scaffold swelike -> data/rebench_ml_{steps,runs}.parquet
"""
import glob
import json
import os
import sys
from multiprocessing import Pool

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from drw.rebench import steps_from_rebench  # noqa: E402
from drw.waste import WASTE_ORDER, label_run  # noqa: E402

OUT_WEIGHT = 4.0
SUBSETS = {"py": ("py-*.parquet", "swelike-py", "rebench"), "ml": ("ml-*.parquet", "swelike", "rebench_ml")}
META = ["programming_language", "trajectory_id", "instance_id", "agent_config_id", "canonical_model", "reasoning_effort", "run_index",
        "resolved", "exit_status"]


def process(row):
    traj = json.loads(row["trajectory"])
    return summarize(row, traj, label_run(steps_from_rebench(traj)))


def summarize(row, traj, steps, meta=META):
    n = len(steps)
    w = [s["prompt_chars"] + OUT_WEIGHT * s["thought_chars"] for s in steps]
    tot_w = sum(w) or 1.0
    carried = 0.0
    srows = []
    for k, s in enumerate(steps):
        if s["wasted"]:
            carried += (s["thought_chars"] + s["obs_chars"]) * (n - k - 1)
        srows.append(dict(trajectory_id=row["trajectory_id"], step=k, n_steps=n, kind=s["kind"], cmd=(s["cmd"] or "")[:300],
                          returncode=s["returncode"], obs_chars=s["obs_chars"], thought_chars=s["thought_chars"],
                          prompt_chars=s["prompt_chars"], weight=w[k], wasted=s["wasted"], waste_primary=s["waste_primary"],
                          **{f"w_{x}": s[f"w_{x}"] for x in WASTE_ORDER}))
    usage = traj.get("usage") or {}
    tok = usage.get("tokens") or {}
    direct = sum(wk for wk, s in zip(w, steps) if s["wasted"]) / tot_w
    run = {k: row[k] for k in meta}
    run.update(n_steps=n, cost=usage.get("cost_usd"), tokens_total=tok.get("total"), model_calls=usage.get("model_calls"),
               n_wasted=sum(s["wasted"] for s in steps), waste_cost_share_direct=direct,
               waste_cost_share_upper=min(1.0, direct + carried / tot_w),
               **{f"n_{x}": sum(s[f"w_{x}"] for s in steps) for x in WASTE_ORDER})
    return srows, run


def main(raw, out, subset="py"):
    pattern, scaffold, tag = SUBSETS[subset]
    step_rows, run_rows = [], []
    with Pool(4) as pool:
        for f in sorted(glob.glob(os.path.join(raw, pattern))):
            df = pd.read_parquet(f, columns=META + ["scaffold", "trajectory"])
            df = df[df.scaffold == scaffold]
            for srows, run in pool.imap_unordered(process, df.to_dict("records"), chunksize=16):
                step_rows.extend(srows)
                run_rows.append(run)
            print(os.path.basename(f), len(run_rows), flush=True)
    # imap_unordered returns rows in nondeterministic order; sort so seeded bootstraps reproduce
    steps = pd.DataFrame(step_rows).sort_values(["trajectory_id", "step"], kind="stable").reset_index(drop=True)
    steps.to_parquet(os.path.join(out, f"{tag}_steps.parquet"), index=False)
    runs = pd.DataFrame(run_rows).sort_values(["agent_config_id", "trajectory_id"], kind="stable").reset_index(drop=True)
    runs.to_parquet(os.path.join(out, f"{tag}_runs.parquet"), index=False)
    print("runs", len(runs), "steps", len(step_rows), "configs", runs.agent_config_id.nunique())


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "py")
