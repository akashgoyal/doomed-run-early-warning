"""Pre-registered analysis of the waste-intervention experiment (docs/methods_plan.md).

Reads <run_dir>/results.jsonl and reports intervene minus control, paired by task, with 95%
task-cluster bootstrap CIs (2,000 replicates, seed 0):
- primary cost: ratio of mean total tokens (prompt + completion) per run;
- primary safety: resolve-rate difference, non-inferiority margin 4 points;
- secondary: steps, detector-flagged waste and interventions per run, step-limit exits, pass@k.
Only tasks with at least one finished run in both arms enter the comparison.

Usage: uv run python scripts/analyze_experiment.py runs/exp1 [results/exp1_analysis.json]
"""
import json
import sys

import numpy as np
import pandas as pd

MARGIN = 0.04
N_BOOT, SEED = 2000, 0


def main(run_dir, out=None):
    df = pd.read_json(f"{run_dir}/results.jsonl", lines=True)
    df["tokens"] = df.prompt_tokens + df.completion_tokens
    df["limit_exit"] = df.exit_status.isin(["LimitsExceeded", "RepeatedFormatError", "TimeExceeded"])
    df["infra_error"] = df.error.fillna("").str.startswith(("RuntimeError", "docker", "container"))
    both = df.groupby("task").arm.nunique()
    df = df[df.task.isin(both[both == 2].index) & ~df.infra_error]
    per = df.groupby(["task", "arm"]).agg(resolved=("resolved", "mean"), tokens=("tokens", "mean"), steps=("n_steps", "mean"),
                                          wasted=("n_wasted", "mean"), intervened=("n_intervened", "mean"),
                                          limit_exit=("limit_exit", "mean"), solved_any=("resolved", "max"), n=("run", "size"))
    per = per.unstack("arm")
    tasks = per.index.values
    rng = np.random.default_rng(SEED)

    def stats(ix):
        p = per.loc[ix]
        c, i = (lambda k: p[(k, "control")]), (lambda k: p[(k, "intervene")])
        return dict(token_ratio=i("tokens").mean() / c("tokens").mean(),
                    resolved_diff=i("resolved").mean() - c("resolved").mean(),
                    steps_diff=i("steps").mean() - c("steps").mean(),
                    wasted_diff=i("wasted").mean() - c("wasted").mean(),
                    limit_exit_diff=i("limit_exit").mean() - c("limit_exit").mean(),
                    pass_at_k_diff=i("solved_any").mean() - c("solved_any").mean())

    point = stats(tasks)
    boots = pd.DataFrame([stats(rng.choice(tasks, len(tasks))) for _ in range(N_BOOT)])
    ci = {k: [float(boots[k].quantile(0.025)), float(boots[k].quantile(0.975))] for k in point}
    arms = df.groupby("arm").agg(runs=("run", "size"), resolved=("resolved", "mean"), tokens=("tokens", "mean"),
                                 steps=("n_steps", "mean"), wasted=("n_wasted", "mean"), intervened=("n_intervened", "mean"),
                                 limit_exit=("limit_exit", "mean")).round(4)
    res = dict(tasks=len(tasks), runs=len(df), arms=arms.to_dict("index"),
               effects={k: dict(estimate=round(float(v), 4), ci95=[round(x, 4) for x in ci[k]]) for k, v in point.items()},
               cost_saving_claimed=bool(ci["token_ratio"][1] < 1),
               non_inferior=bool(ci["resolved_diff"][0] > -MARGIN), margin=MARGIN)
    print(json.dumps(res, indent=1))
    if out:
        json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
