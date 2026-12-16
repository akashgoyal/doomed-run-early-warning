"""Why the two literatures disagree: AUROC of waste for failure at four levels of control, all datasets.

  pooled                  all runs compared with all runs (what most monitors report)
  same model, any task    pairs within one config: task difficulty still varies
  same task, any model    pairs within one task: model strength still varies
  same model, same task   pairs among a config's own attempts at one task (the within-task test)

Each AUROC is pooled over pairs inside the groups (pairs across groups don't count), with a 95%
task-cluster bootstrap CI (300 replicates). Runs with zero steps are dropped. SWE-bench Verified has
one attempt per task, so its last level is missing. The OpenHands corpus is one model, so its
"same model, any task" level equals pooled. The same is done for log run length.

Usage: uv run python scripts/control_levels.py data results
"""
import json
import os
import sys

import numpy as np
import pandas as pd

DATASETS = [("swebench_verified", "runs", "SWE-bench Verified"), ("rebench", "rebench", "SWE-rebench"),
            ("rebench_ml", "rebench_ml", "SWE-rebench ML"), ("cli", "cli", "Vendor CLIs"),
            ("cli_ml", "cli_ml", "Vendor CLIs ML"), ("tb2", "tb2", "TB2 Terminus-2"), ("tb2h", "tb2h", "TB2 harnesses"),
            ("openhands", "oh", "OpenHands corpus")]
LEVELS = [("pooled", None), ("same_model_any_task", "agent_config_id"), ("same_task_any_model", "instance_id"),
          ("same_model_same_task", "grp")]
N_BOOT = 300
RNG = np.random.default_rng(0)


def load(data, out, tag):
    if tag == "runs":
        r = pd.read_parquet(os.path.join(data, "runs.parquet"))
        ok = pd.read_csv(os.path.join(out, "per_submission.csv"))
        r = r[r.submission.isin(ok[ok.label_ok].submission)].rename(columns={"submission": "agent_config_id"})
    else:
        r = pd.read_parquet(os.path.join(data, f"{tag}_runs.parquet"))
    r = r[r.n_steps > 0].copy()
    r["failed"] = (~r.resolved.astype(bool)).astype(int)
    r["waste_rate"] = r.n_wasted / r.n_steps
    r["log_steps"] = np.log1p(r.n_steps)
    r["grp"] = r.agent_config_id + "|" + r.instance_id
    return r.reset_index(drop=True)


def level_auc(d, col, group):
    """Pair-weighted AUROC within groups (Mann-Whitney U from within-group average ranks; ties count
    1/2). Equals same_task_auroc (and roc_auc_score when group is None); vectorised for the bootstrap."""
    key = np.zeros(len(d), dtype=np.int64) if group is None else pd.factorize(d[group])[0]
    y = d.failed.values
    r = pd.Series(d[col].values).groupby(key).rank(method="average").values
    n1 = np.bincount(key, weights=y)
    n = np.bincount(key).astype(float)
    rs = np.bincount(key, weights=r * y)
    pairs = n1 * (n - n1)
    u = rs - n1 * (n1 + 1) / 2
    ok = pairs > 0
    return float(u[ok].sum() / pairs[ok].sum()) if ok.any() else float("nan")


def boot(d, col, group):
    tasks = d.instance_id.unique()
    idx = {t: g.index.values for t, g in d.groupby("instance_id")}
    vals = []
    for _ in range(N_BOOT):
        samp = RNG.choice(tasks, size=len(tasks), replace=True)
        rows = np.concatenate([idx[t] for t in samp])
        b = d.loc[rows].copy()
        rep = np.repeat(np.arange(len(samp)), [len(idx[t]) for t in samp])
        b["instance_id"] = rep.astype(str)  # duplicated tasks become distinct tasks
        b["grp"] = b.agent_config_id + "|" + b.instance_id
        vals.append(level_auc(b.reset_index(drop=True), col, group))
    return [float(np.nanpercentile(vals, 2.5)), float(np.nanpercentile(vals, 97.5))]


def main(data, out):
    R = {}
    for name, tag, _ in DATASETS:
        d = load(data, out, tag)
        multi = d.groupby("grp").size().max() > 1
        R[name] = {}
        for col in ["waste_rate", "log_steps"]:
            R[name][col] = {}
            for lev, grp in LEVELS:
                if lev == "same_model_same_task" and not multi:
                    continue
                R[name][col][lev] = dict(auroc=float(level_auc(d, col, grp)), ci95=boot(d, col, grp))
        print(name, {k: round(v["auroc"], 3) for k, v in R[name]["waste_rate"].items()})
    od = os.path.join(out, "extras")
    os.makedirs(od, exist_ok=True)
    json.dump(R, open(os.path.join(od, "control_levels.json"), "w"), indent=1)
    figure(R, od)


def figure(R, od):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    labels = ["Pooled", "Same model,\nany task", "Same task,\nany model", "Same model,\nsame task"]
    fig, ax = plt.subplots(figsize=(7.2, 4.2))
    for i, (name, _, nice) in enumerate(DATASETS):
        lv = R[name]["waste_rate"]
        xs = [j for j, (k, _) in enumerate(LEVELS) if k in lv]
        ys = [lv[LEVELS[j][0]]["auroc"] for j in xs]
        lo = [lv[LEVELS[j][0]]["ci95"][0] for j in xs]
        hi = [lv[LEVELS[j][0]]["ci95"][1] for j in xs]
        off = (i - 3.5) * 0.045
        x = np.array(xs) + off
        line, = ax.plot(x, ys, "-o", ms=4, lw=1.2, label=nice)
        ax.vlines(x, lo, hi, color=line.get_color(), lw=0.8, alpha=0.7)
    ax.axhline(0.5, color="black", lw=0.8)
    ax.set_xticks(range(len(labels)))
    ax.set_xticklabels(labels, fontsize=8)
    ax.set_ylabel("AUROC of waste rate for failure")
    ax.set_title("Waste separates models, not tasks or a model's own attempts", fontsize=10)
    ax.legend(frameon=False, fontsize=7, ncol=2, loc="upper right")
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(os.path.join(od, "fig_control_levels.png"), dpi=200)


if __name__ == "__main__":
    main(*sys.argv[1:3])
