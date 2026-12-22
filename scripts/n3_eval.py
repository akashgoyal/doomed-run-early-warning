"""N3: evaluate StopLoss failure scores on our SWE-rebench runs (docs/n3_stoploss_plan.md).

At each fixed check k, every run with at least k tool steps has one score; AUROC for failure is
reported at the four levels of release/eval_within.py (pooled, same task, same agent, same agent
and task), with (task)-cluster bootstrap CIs (2,000 replicates, seed 0) for the task levels and the
pooled level. Done for all runs and again without the repositories StopLoss trained on.

Usage: python scripts/n3_eval.py runs/n3/windows.jsonl.gz runs/n3/scores.jsonl results/n3 [--base-scores runs/n3/scores_base.jsonl]
"""
import argparse
import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "release"))
from eval_within import auc, boot, group_u  # noqa: E402

LEVELS = ["pooled", "same_task", "same_agent", "same_agent_task"]
META_COLS = ["id", "trajectory_id", "k", "agent_config_id", "instance_id", "resolved", "repo_in_stoploss_train",
             "task_in_stoploss_train", "n_tokens", "middle_omitted"]


def load_windows(path):
    rows = []
    with gzip.open(path, "rt") if path.endswith(".gz") else open(path) as f:
        for line in f:
            w = json.loads(line)
            rows.append({c: w[c] for c in META_COLS})
    return pd.DataFrame(rows)


def load_scores(path):
    s = pd.read_json(path, lines=True)
    return s.drop_duplicates("id", keep="last").drop(columns=["n_tokens"], errors="ignore")


def levels(d, n_boot, seed=0):
    d = d.assign(dataset="rebench", failed=(1 - d.resolved).astype(np.int64), score=d.p_abort.astype(float))
    rng = np.random.default_rng(seed)
    out = {}
    for lev in LEVELS:
        a = group_u(d, "score", lev)
        if lev == "pooled":  # one comparison group: bootstrap over tasks by resampling runs' tasks
            out[lev] = dict(auroc=round(auc(a), 4), ci95=pooled_boot(d, n_boot, rng))
        else:  # same_agent has one cluster (the dataset): no interval
            ci = boot(a, n_boot, rng)
            out[lev] = dict(auroc=round(auc(a), 4), ci95=[round(x, 4) for x in ci] if ci else None,
                            pairs=int(a.pairs.sum()), groups=int(len(a)))
    return out


def pooled_boot(d, n_boot, rng):
    tasks = d.instance_id.unique()
    by = {t: g for t, g in d.groupby("instance_id")}
    vals = []
    for _ in range(n_boot):
        s = pd.concat([by[t] for t in rng.choice(tasks, len(tasks))], ignore_index=True)
        y, x = s.failed.values, s.score.values
        n1, n0 = y.sum(), len(y) - y.sum()
        if n1 == 0 or n0 == 0:
            continue
        r = pd.Series(x).rank().values
        vals.append((r[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))
    return [round(float(np.percentile(vals, 2.5)), 4), round(float(np.percentile(vals, 97.5)), 4)]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("windows")
    ap.add_argument("scores")
    ap.add_argument("out_dir")
    ap.add_argument("--base-scores", default="", help="scores with the LoRA off (sanity check: the adapter changes scores)")
    ap.add_argument("--boot", type=int, default=2000)
    a = ap.parse_args(argv)
    w = load_windows(a.windows)
    s = load_scores(a.scores)
    d = w.merge(s, on="id", how="inner")
    checks = dict(windows=len(w), scored=len(d), missing=int(len(w) - len(d)),
                  token_count_mismatch=int(((d.tokens_evaluated != d.n_tokens) & d.tokens_evaluated.notna()).sum()),
                  readout_outside_top=int((d.n_missing > 0).sum()), p3_median=round(float(d.p3.median()), 4),
                  p3_min=round(float(d.p3.min()), 4), middle_omitted_share=round(float(d.middle_omitted.mean()), 4),
                  runs=int(d.trajectory_id.nunique()), agents=int(d.agent_config_id.nunique()), tasks=int(d.instance_id.nunique()))
    res = dict(checks=checks, by_k={}, by_k_held_out_repos={})
    for k, g in d.groupby("k"):
        res["by_k"][int(k)] = dict(runs=len(g), fail_rate=round(float(1 - g.resolved.mean()), 4), **levels(g, a.boot))
        h = g[~g.repo_in_stoploss_train.astype(bool)]
        res["by_k_held_out_repos"][int(k)] = dict(runs=len(h), tasks=int(h.instance_id.nunique()), **levels(h, a.boot))
    if a.base_scores:
        b = load_scores(a.base_scores).merge(s, on="id", suffixes=("_base", ""))
        res["lora_check"] = dict(windows=len(b), mean_abs_diff=round(float((b.p_abort - b.p_abort_base).abs().mean()), 4),
                                 corr=round(float(np.corrcoef(b.p_abort, b.p_abort_base)[0, 1]), 4) if len(b) > 2 else None)
    L = ["# N3: StopLoss (Qwen2.5-7B-Instruct, seed 0) on our SWE-rebench runs", "",
         f"Checks: {checks}", "", "AUROC for failure [95% CI]; 0.5 = chance.", "",
         "| k | runs | fail rate | pooled | same task | same agent | same agent & task |", "|---|---|---|---|---|---|---|"]

    def cell(x):
        return f"{x['auroc']:.3f}" + (f" [{x['ci95'][0]:.3f}, {x['ci95'][1]:.3f}]" if x.get("ci95") else "")
    for k, r in res["by_k"].items():
        L.append(f"| {k} | {r['runs']} | {r['fail_rate']:.2f} | " + " | ".join(cell(r[lev]) for lev in LEVELS) + " |")
    L += ["", "Without the repositories in StopLoss's training data:", "",
          "| k | runs | tasks | pooled | same task | same agent | same agent & task |", "|---|---|---|---|---|---|---|"]
    for k, r in res["by_k_held_out_repos"].items():
        L.append(f"| {k} | {r['runs']} | {r['tasks']} | " + " | ".join(cell(r[lev]) for lev in LEVELS) + " |")
    if "lora_check" in res:
        L += ["", f"LoRA check (adapter on vs off, same windows): {res['lora_check']}"]
    md = "\n".join(L) + "\n"
    print(md)
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "analysis.json").write_text(json.dumps(res, indent=1))
    (out / "summary.md").write_text(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
