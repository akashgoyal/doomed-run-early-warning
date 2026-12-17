"""Difficulty invariance under three waste definitions: v1, v2 final and the two high-precision
rules (format errors + exact repeats).

Per dataset:
  1. hard vs easy half of tasks (split at the median task resolve rate): mean waste per half
     (agent-averaged) and the difference, with a 1000-draw task bootstrap interval;
  2. task-level Spearman between task resolve rate and task mean waste after removing each
     config's mean (so agent mix cannot drive it), with a task bootstrap interval;
  3. agreement of agent waste ranks between the two halves.

Usage: uv run python scripts/difficulty_v2.py data results
"""
import json
import os
import sys

import numpy as np
from scipy.stats import spearmanr

sys.path.insert(0, os.path.dirname(__file__))
from agent_experiments import DATASETS, load  # noqa: E402

N_BOOT = 1000


def measures(r):
    n = r.n_steps.clip(lower=1)
    out = {"v1": r.n_wasted / n, "high_precision": (r.n_format_error + r.n_exact_repeat) / n}
    if "n_wasted2_final" in r and r.n_wasted2_final.notna().all():
        out["v2_final"] = r.n_wasted2_final / n
    return out


def one(r, w, rng):
    r = r.assign(w=w.values)
    ease = r.groupby("instance_id").resolved.mean()
    tasks = ease.index.values
    # config-demeaned waste, averaged per task
    r["wd"] = r.w - r.groupby("agent_config_id").w.transform("mean")
    tw = r.groupby("instance_id").wd.mean().loc[tasks]
    ct = r.groupby(["instance_id", "agent_config_id"]).w.mean().unstack()  # task x config

    def stats(idx):
        e = ease.values[idx]
        med = np.median(e)
        hard, easy = idx[e <= med], idx[e > med]
        if len(hard) == 0 or len(easy) == 0:
            return np.nan, np.nan, np.nan
        h = np.nanmean(ct.values[hard], axis=0)
        z = np.nanmean(ct.values[easy], axis=0)
        return np.nanmean(h), np.nanmean(z), spearmanr(e, tw.values[idx]).statistic

    all_idx = np.arange(len(tasks))
    h, z, rho = stats(all_idx)
    boots = np.array([stats(rng.choice(all_idx, len(all_idx))) for _ in range(N_BOOT)])
    diff = boots[:, 0] - boots[:, 1]
    e = ease.values
    hard_m = np.nanmean(ct.values[e <= np.median(e)], axis=0)
    easy_m = np.nanmean(ct.values[e > np.median(e)], axis=0)
    ok = ~np.isnan(hard_m) & ~np.isnan(easy_m)
    rank_rho = spearmanr(hard_m[ok], easy_m[ok]).statistic if ok.sum() > 2 else np.nan
    return dict(hard_half_waste=float(h), easy_half_waste=float(z), hard_minus_easy=float(h - z),
                hard_minus_easy_ci95=[float(np.nanpercentile(diff, 2.5)), float(np.nanpercentile(diff, 97.5))],
                relative_diff=float((h - z) / ((h + z) / 2)),
                spearman_task_ease_vs_agent_adjusted_waste=float(rho),
                spearman_ci95=[float(np.nanpercentile(boots[:, 2], 2.5)), float(np.nanpercentile(boots[:, 2], 97.5))],
                agent_rank_rho_hard_vs_easy=float(rank_rho), configs=int(ok.sum()), tasks=int(len(tasks)))


def main(data, results):
    R = {}
    for tag, src, label in DATASETS:
        r = load(data, results, src)
        R[tag] = {"label": label}
        for name, w in measures(r).items():
            rng = np.random.default_rng(7)
            R[tag][name] = s = one(r, w, rng)
            print(f"{label:28s} {name:15s} hard {s['hard_half_waste']:.4f} easy {s['easy_half_waste']:.4f} "
                  f"diff {s['hard_minus_easy']:+.4f} [{s['hard_minus_easy_ci95'][0]:+.4f}, {s['hard_minus_easy_ci95'][1]:+.4f}] "
                  f"rho(ease, adj waste) {s['spearman_task_ease_vs_agent_adjusted_waste']:+.3f} "
                  f"[{s['spearman_ci95'][0]:+.3f}, {s['spearman_ci95'][1]:+.3f}] rank rho {s['agent_rank_rho_hard_vs_easy']:.3f}",
                  flush=True)
    out = os.path.join(results, "agent_level", "difficulty_v2.json")
    with open(out, "w") as f:
        json.dump(R, f, indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:3])
