"""E4 analysis (docs/novelty_plan.md, E4; fixed 2026-12-23): agents assigned on identical infrastructure.

Cells: control-arm runs of one agent each (same 99 tasks, 5 attempts, seeds, scaffold, pod type):
gpt-oss-20b medium (Experiment 1), 120b medium (E1b), 20b low, 20b high (E4), Gemma (E4).
Any subset can be given; tasks are restricted to those present in every cell given.

1. Per cell: runs, resolve rate, steps, waste rate (n_wasted / n_steps, the runner's rule), wasted
   steps, tokens per run (runner totals), repeated-format exits.
2. Variance decomposition (Section 4.1 code: scripts/agent_level.py) of the rank-transformed waste
   rate and of pass/fail: share explained by agent, by task, agent + task (additive), and agent x
   task cell means; the rest (1 - cells) is run to run.
3. Effort contrasts (20b low -> medium -> high) on waste rate and resolve: per-task mean
   differences, task-paired bootstrap (2,000, seed 0). Model contrast 20b vs 120b (medium) the same
   way, for the prediction "effort moves waste by less than the model change does".
Predictions: agent share > task share for waste, the reverse for pass/fail; |effort contrast on
waste| < |model contrast|. The Gemma leaderboard comparison needs the SWE-rebench leaderboard data
(not on the pods) and is done in the main session.

Usage: python scripts/analyze_e4.py results/e4 20b_medium=runs/exp1 20b_low=runs/e4_20b_low [...]
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

N_BOOT, SEED = 2000, 0
EFFORT = [("20b_low", "20b_medium"), ("20b_medium", "20b_high"), ("20b_low", "20b_high")]
MODEL = [("20b_medium", "120b_medium"), ("20b_medium", "gemma")]


def load_cell(d: Path) -> pd.DataFrame:
    rows = []
    for ln in (d / "results.jsonl").read_text().splitlines():
        try:
            rows.append(json.loads(ln))
        except json.JSONDecodeError:
            pass
    df = pd.DataFrame(rows).drop_duplicates(["task", "arm", "run"])
    df = df[(df.arm == "control") & ~df.error.fillna("").str.startswith(("RuntimeError", "docker", "container"))]
    df = df.assign(resolved=df.resolved.astype(bool).astype(int), waste_rate=df.n_wasted / df.n_steps.clip(lower=1),
                   tokens=df.prompt_tokens.fillna(0) + df.completion_tokens.fillna(0),
                   format_exit=(df.exit_status == "RepeatedFormatError").astype(int))
    return df[["task", "run", "resolved", "n_steps", "n_wasted", "waste_rate", "tokens", "format_exit"]]


def r2_of_means(y, keys):
    m = y.groupby(keys).transform("mean")
    return float(1 - ((y - m) ** 2).sum() / ((y - y.mean()) ** 2).sum())


def r2_additive(df, col):  # as scripts/agent_level.py (alternating projections)
    y = df[col] - df[col].mean()
    a = pd.Series(0.0, index=df.index)
    b = pd.Series(0.0, index=df.index)
    for _ in range(50):
        a = (y - b).groupby(df.agent).transform("mean")
        b = (y - a).groupby(df.task).transform("mean")
    return float(1 - ((y - a - b) ** 2).sum() / (y ** 2).sum())


def decomposition(r: pd.DataFrame) -> dict:
    out = {}
    for col in ("waste_rank", "resolved"):
        cells = r2_of_means(r[col], [r.agent, r.task])
        out[col] = dict(agent=round(r2_of_means(r[col], r.agent), 3), task=round(r2_of_means(r[col], r.task), 3),
                        agent_plus_task=round(r2_additive(r, col), 3), agent_x_task_cells=round(cells, 3), run=round(1 - cells, 3))
    return out


def contrast(r: pd.DataFrame, a: str, b: str, col: str, rng) -> dict | None:
    if a not in set(r.agent) or b not in set(r.agent):
        return None
    m = r[r.agent.isin([a, b])].groupby(["task", "agent"])[col].mean().unstack().dropna()
    d = (m[b] - m[a]).values
    boots = [d[rng.integers(0, len(d), len(d))].mean() for _ in range(N_BOOT)]
    return dict(diff=round(float(d.mean()), 4), ci95=[round(float(x), 4) for x in np.percentile(boots, [2.5, 97.5])], tasks=len(d))


def main(out_dir, *cells):
    parts = []
    for c in cells:
        name, path = c.split("=", 1)
        parts.append(load_cell(Path(path)).assign(agent=name))
    r = pd.concat(parts, ignore_index=True)
    common = set.intersection(*[set(g.task) for _, g in r.groupby("agent")])
    r = r[r.task.isin(common)].reset_index(drop=True)
    r["waste_rank"] = r.waste_rate.rank(pct=True)
    rng = np.random.default_rng(SEED)
    per = {a: dict(runs=len(g), tasks=g.task.nunique(), resolved=round(g.resolved.mean(), 4), steps=round(g.n_steps.mean(), 1),
                   waste_rate=round(g.waste_rate.mean(), 4), wasted_steps=round(g.n_wasted.mean(), 2),
                   tokens_per_run=round(g.tokens.mean()), format_exits=round(g.format_exit.mean(), 4)) for a, g in r.groupby("agent", sort=False)}
    res = dict(cells=per, tasks=len(common), decomposition=decomposition(r) if r.agent.nunique() > 1 else None,
               effort={f"{a}->{b}": {k: contrast(r, a, b, k, rng) for k in ("waste_rate", "resolved")} for a, b in EFFORT},
               model={f"{a}->{b}": {k: contrast(r, a, b, k, rng) for k in ("waste_rate", "resolved")} for a, b in MODEL})
    dec = res["decomposition"]
    pred = {}
    if dec:
        pred["waste: agent share > task share"] = dec["waste_rank"]["agent"] > dec["waste_rank"]["task"]
        pred["pass/fail: task share > agent share"] = dec["resolved"]["task"] > dec["resolved"]["agent"]
    e = res["effort"]["20b_low->20b_high"]["waste_rate"] or res["effort"]["20b_low->20b_medium"]["waste_rate"]
    mo = res["model"]["20b_medium->120b_medium"]["waste_rate"] or res["model"]["20b_medium->gemma"]["waste_rate"]
    if e and mo:
        pred["|effort contrast on waste| < |model contrast|"] = abs(e["diff"]) < abs(mo["diff"])
    res["predictions"] = pred
    L = [f"# E4 analysis ({', '.join(cells)})", "", f"Tasks in every cell: {len(common)}", "",
         "| cell | runs | resolved | steps | waste rate | wasted steps | tokens/run | format exits |", "|---|---|---|---|---|---|---|---|"]
    L += [f"| {a} | {v['runs']} | {v['resolved']} | {v['steps']} | {v['waste_rate']} | {v['wasted_steps']} | {v['tokens_per_run']} | {v['format_exits']} |" for a, v in per.items()]
    if dec:
        L += ["", "Variance shares (rank-transformed waste rate; pass/fail):", "", "| outcome | agent | task | agent + task | agent x task cells | run |", "|---|---|---|---|---|---|"]
        L += [f"| {k} | {v['agent']} | {v['task']} | {v['agent_plus_task']} | {v['agent_x_task_cells']} | {v['run']} |" for k, v in dec.items()]
    L += ["", "Contrasts (b minus a, per-task means, task bootstrap):", "", "| contrast | waste rate [95% CI] | resolved [95% CI] |", "|---|---|---|"]
    for grp in ("effort", "model"):
        for k, v in res[grp].items():
            if v["waste_rate"]:
                L.append(f"| {k} | {v['waste_rate']['diff']} {v['waste_rate']['ci95']} | {v['resolved']['diff']} {v['resolved']['ci95']} |")
    L += ["", "Predictions (fixed in advance): " + (json.dumps(pred) if pred else "need at least two cells")]
    md = "\n".join(L) + "\n"
    print(md)
    o = Path(out_dir)
    o.mkdir(parents=True, exist_ok=True)
    (o / "analysis.json").write_text(json.dumps(res, indent=1, default=float))
    (o / "summary.md").write_text(md)


if __name__ == "__main__":
    main(*sys.argv[1:])
