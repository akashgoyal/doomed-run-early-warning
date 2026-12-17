"""Build the release artefact (N6): per-run waste labels for all datasets, a canonical task split,
and a standalone within-(agent, task) evaluation harness (release/eval_within.py).

Usage: uv run python scripts/build_release.py data release
Writes release/runs_labels.parquet, release/splits.parquet, release/MANIFEST.json.
"""
import hashlib
import json
import os
import sys

import numpy as np
import pandas as pd

TAGS = ["swebench", "rebench", "rebench_ml", "cli", "cli_ml", "tb2", "tb2h", "oh"]
WT_BENCH = {"swebench": "swebench_verified"}
V1_TYPES = ["format_error", "exact_repeat", "repeated_error", "redundant_view", "timeout", "output_overflow"]
V2_TYPES = ["format_error", "exact_repeat", "rerun_unchanged", "repeated_error", "redundant_view", "timeout"]
N_FOLDS = 5


def load_runs(data, tag):
    if tag == "swebench":
        r = pd.read_parquet(os.path.join(data, "runs.parquet"))
        r = r.rename(columns={"submission": "agent_config_id", "api_calls": "model_calls"})
        r["trajectory_id"] = r.agent_config_id + "/" + r.instance_id
        r["run_index"] = 0
        v2 = pd.read_parquet(os.path.join(data, "swebench_v2.parquet")).rename(columns={"submission": "agent_config_id"})
        r = r.merge(v2, on=["agent_config_id", "instance_id"], how="left", validate="1:1")
    else:
        r = pd.read_parquet(os.path.join(data, f"{tag}_runs.parquet"))
        v2 = pd.read_parquet(os.path.join(data, f"{tag}_v2.parquet"))
        r = r.merge(v2, on="trajectory_id", how="left", validate="1:1")
    out = pd.DataFrame({
        "dataset": tag,
        "trajectory_id": r.trajectory_id,
        "agent_config_id": r.agent_config_id,
        "instance_id": r.instance_id,
        "run_index": r.run_index.astype("Int64"),
        "resolved": r.resolved.astype("boolean"),
        "exit_status": r.exit_status.astype(str),
        "n_steps": r.n_steps.astype("Int64"),
        "n_wasted_v1": r.n_wasted.astype("Int64"),
        "n_wasted_v2": r.n_wasted2_final.astype("Int64"),
    })
    for t in V1_TYPES:
        out[f"v1_{t}"] = r[f"n_{t}"].astype("Int64")
    for t in V2_TYPES:
        out[f"v2_{t}"] = r[f"n2_{t}"].astype("Int64")
    out["waste_rate_v1"] = out.n_wasted_v1 / out.n_steps.where(out.n_steps > 0)
    out["waste_rate_v2"] = out.n_wasted_v2 / out.n_steps.where(out.n_steps > 0)
    return out


def task_fold(dataset, instance_id):
    h = hashlib.sha256(f"{dataset}|{instance_id}".encode()).hexdigest()
    return int(h[:8], 16) % N_FOLDS


def main(data, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    runs = pd.concat([load_runs(data, t) for t in TAGS], ignore_index=True)
    wt = pd.read_parquet(os.path.join(data, "wasted_tokens_runs.parquet"),
                         columns=["benchmark", "trajectory_id", "tok_in", "tok_cached", "tok_out",
                                  "wasted_direct", "wasted_upper", "share_direct", "share_upper", "method"])
    wt["dataset"] = wt.benchmark.replace({v: k for k, v in WT_BENCH.items()})
    wt = wt.drop(columns="benchmark").rename(columns={"method": "token_method", "wasted_direct": "tok_wasted_direct",
                                                      "wasted_upper": "tok_wasted_upper",
                                                      "share_direct": "tok_share_direct", "share_upper": "tok_share_upper"})
    runs = runs.merge(wt, on=["dataset", "trajectory_id"], how="left", validate="1:1")
    assert not runs.duplicated(["dataset", "trajectory_id"]).any()
    runs.to_parquet(os.path.join(out_dir, "runs_labels.parquet"), index=False)

    tasks = runs[["dataset", "instance_id"]].drop_duplicates().reset_index(drop=True)
    tasks["fold"] = [task_fold(d, i) for d, i in zip(tasks.dataset, tasks.instance_id)]
    tasks.to_parquet(os.path.join(out_dir, "splits.parquet"), index=False)

    man = {}
    for tag, g in runs.groupby("dataset", sort=False):
        grp = g.dropna(subset=["resolved"]).groupby(["agent_config_id", "instance_id"]).resolved
        mixed = int(((grp.sum() > 0) & (grp.sum() < grp.size())).sum())
        man[tag] = dict(runs=int(len(g)), agents=int(g.agent_config_id.nunique()), tasks=int(g.instance_id.nunique()),
                        resolved_known=int(g.resolved.notna().sum()), resolve_rate=round(float(g.resolved.mean()), 4),
                        mixed_agent_task_groups=mixed, v2_coverage=round(float(g.n_wasted_v2.notna().mean()), 4),
                        token_coverage=round(float(g.tok_share_direct.notna().mean()), 4))
    man["_total_runs"] = int(len(runs))
    man["_folds"] = {str(k): int(v) for k, v in tasks.fold.value_counts().sort_index().items()}
    with open(os.path.join(out_dir, "MANIFEST.json"), "w") as f:
        json.dump(man, f, indent=1)
    print(json.dumps(man, indent=1))


if __name__ == "__main__":
    main(*(sys.argv[1:3] if len(sys.argv) > 2 else ("data", "release")))
