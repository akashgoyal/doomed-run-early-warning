"""Experiments for the position "wasted effort is a property of the agent, not of the run".

A. Variance components (random-effects ANOVA, expected mean squares) for the run-level waste rate
   and for pass/fail: config, task, config x task, attempt-to-attempt residual. Each dataset is
   made balanced first: n = the most common number of attempts per (config, task) cell, tasks with
   any cell short of n are dropped, and the first n attempts (by run_index) are kept. Intervals
   come from half-sampling without replacement: draw half the configs and half the tasks (500
   draws, seed 0) and use point +/- 1.96 x SD of the half-sample shares, clipped to [0, 1]. Half
   samples without replacement have about the variance of the full-sample estimate. A with-
   replacement (pigeonhole) bootstrap was tried first and rejected: duplicated levels bias variance
   shares upward, and its intervals did not contain the point estimates.
   With one attempt per cell (SWE-bench Verified), interaction and residual are not separable.
B. Benchmark as a factor (the test against arXiv 2611.07238, which pools 5 benchmarks and finds that
   waste varies more across tasks than across models). All multi-attempt datasets are pooled.
   Shares of variance explained by benchmark, by task (which absorbs benchmark), by task within
   benchmark, by model and by config. Plus the waste-vs-resolve correlation across (config,
   benchmark) cells pooled and within benchmark (Simpson check of their "no trade-off").
C. Agent changes as a quasi-experiment. Pairs of configs run on the same tasks that differ in one
   thing: effort level, scaffold/harness (same model), or a model upgrade within one family on the
   same scaffold. For each pair: change in waste rate and resolve rate with task-bootstrap 95% CIs
   (1000 draws, seed 0), and the same change on the hard and easy task halves. Placebo: pairs of
   independent leaderboard entries with the same model, scaffold and effort ("replicate").

Usage: uv run python scripts/agent_experiments.py data results
"""
import json
import os
import re
import sys
from itertools import combinations

import matplotlib
import numpy as np
import pandas as pd
from scipy.stats import spearmanr

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

N_BOOT = 500
DATASETS = [("swebench_verified", "runs", "SWE-bench Verified"), ("rebench", "rebench", "SWE-rebench"),
            ("rebench_ml", "rebench_ml", "SWE-rebench multilingual"), ("cli", "cli", "Vendor CLIs"),
            ("cli_ml", "cli_ml", "Vendor CLIs multilingual"), ("tb2", "tb2", "TB2 Terminus-2"),
            ("tb2h", "tb2h", "TB2 harnesses"), ("oh", "oh", "OpenHands corpus")]
# colours: default categorical slots 1-4 (validated defaults, see the dataviz palette reference)
C = ["#257de0", "#f47230", "#00b894", "#f2a600"]
INK, INK2 = "#191919", "#666666"


def norm_model(m):
    m = str(m).lower().replace("_", "-")
    m = re.sub(r"(\d)-(\d)", r"\1.\2", m)
    return m


def load(data, results, src):
    if src == "runs":
        r = pd.read_parquet(os.path.join(data, "runs.parquet"))
        ok = pd.read_csv(os.path.join(results, "per_submission.csv"))
        r = r[r.submission.isin(ok[ok.label_ok].submission)]
        r = r.rename(columns=dict(submission="agent_config_id", model="canonical_model"))
        r["run_index"] = 0
    else:
        r = pd.read_parquet(os.path.join(data, f"{src}_runs.parquet"))
        if "run_index" not in r:
            r["run_index"] = r.groupby(["agent_config_id", "instance_id"]).cumcount()
        if "canonical_model" not in r:
            r["canonical_model"] = r.agent_config_id
    # v2 detector counts (scripts/build_v2_counts.py), when built: merged on the run key
    v2 = os.path.join(data, f"{'swebench' if src == 'runs' else src}_v2.parquet")
    if os.path.exists(v2):
        k = ["submission", "instance_id"] if src == "runs" else ["trajectory_id"]
        d2 = pd.read_parquet(v2)
        if src == "runs":
            d2 = d2.rename(columns=dict(submission="agent_config_id"))
            k = ["agent_config_id", "instance_id"]
        r = r.merge(d2, on=k, how="left")
    r = r[r.resolved.notna()].copy()  # 24 SWE-bench Verified runs have no label, as in analyze.py
    r["resolved"] = r.resolved.astype(float)
    r["waste_rate"] = r.n_wasted / r.n_steps.clip(lower=1)
    r["model"] = r.canonical_model.map(norm_model)
    return r


# ---------------------------------------------------------------- A. variance components
def balanced_cube(r, cols):
    size = r.groupby(["agent_config_id", "instance_id"]).size()
    n = int(size.mode().iloc[0])
    cfgs = sorted(r.agent_config_id.unique())
    ok = size[size >= n].reset_index().groupby("instance_id").agent_config_id.nunique()
    tasks = sorted(ok[ok == len(cfgs)].index)
    s = r[r.instance_id.isin(tasks)].sort_values(["agent_config_id", "instance_id", "run_index"])
    s = s.groupby(["agent_config_id", "instance_id"]).head(n)
    s = s.set_index(["agent_config_id", "instance_id"]).loc[pd.MultiIndex.from_product([cfgs, tasks])]
    return {c: s[c].values.reshape(len(cfgs), len(tasks), n) for c in cols}, len(cfgs), len(tasks), n


def components(Y):
    a, b, n = Y.shape
    g = Y.mean()
    ma, mb, mab = Y.mean(axis=(1, 2)), Y.mean(axis=(0, 2)), Y.mean(axis=2)
    msa = b * n * ((ma - g) ** 2).sum() / (a - 1)
    msb = a * n * ((mb - g) ** 2).sum() / (b - 1)
    msab = n * ((mab - ma[:, None] - mb[None, :] + g) ** 2).sum() / ((a - 1) * (b - 1))
    if n > 1:
        mse = ((Y - mab[:, :, None]) ** 2).sum() / (a * b * (n - 1))
        v = dict(config=(msa - msab) / (b * n), task=(msb - msab) / (a * n), interaction=(msab - mse) / n, residual=mse)
    else:
        v = dict(config=(msa - msab) / b, task=(msb - msab) / a, interaction_plus_residual=msab)
    v = {k: max(x, 0.0) for k, x in v.items()}
    tot = sum(v.values())
    return {k: x / tot for k, x in v.items()}


def one_config_components(Yt):
    b, n = Yt.shape
    mse = ((Yt - Yt.mean(1, keepdims=True)) ** 2).sum() / (b * (n - 1))
    msb = n * ((Yt.mean(1) - Yt.mean()) ** 2).sum() / (b - 1)
    vt = max((msb - mse) / n, 0)
    return dict(task=vt / (vt + mse), residual=mse / (vt + mse))


def var_components(r, rng, cols=("waste_rate", "resolved")):
    cube, a, b, n = balanced_cube(r, list(cols))
    out = dict(configs=a, tasks=b, attempts_per_cell=n, interval="half-sample, point +/- 1.96 SD")
    for c, Y in cube.items():
        if a == 1:
            point = one_config_components(Y[0])
            halves = [one_config_components(Y[0][rng.choice(b, b // 2, replace=False)]) for _ in range(N_BOOT)]
        else:
            point = components(Y)
            halves = [components(Y[rng.choice(a, max(a // 2, 2), replace=False)][:, rng.choice(b, b // 2, replace=False)])
                      for _ in range(N_BOOT)]
        sd = {k: float(np.std([h[k] for h in halves])) for k in point}
        out[c] = dict(point={k: float(v) for k, v in point.items()}, sd=sd,
                      ci95={k: [max(0.0, point[k] - 1.96 * sd[k]), min(1.0, point[k] + 1.96 * sd[k])] for k in point})
    return out


# ---------------------------------------------------------------- B. benchmark as a factor
def r2(y, keys):
    m = y.groupby(keys).transform("mean")
    return float(1 - ((y - m) ** 2).sum() / ((y - y.mean()) ** 2).sum())


FAMILY = {"rebench": "swe_python", "cli": "swe_python", "rebench_ml": "swe_multilingual", "cli_ml": "swe_multilingual",
          "tb2": "terminal_bench", "tb2h": "terminal_bench"}  # datasets that share tasks form one benchmark


def benchmark_factor(frames):
    # benchmark = task family, so a task run under two scaffolds counts once (an earlier version
    # treated each dataset as a benchmark, which split shared tasks and inflated the task share)
    p = pd.concat([f.assign(benchmark=FAMILY[t], dataset=t) for t, f in frames.items()], ignore_index=True)
    p["task"] = p.benchmark + "|" + p.instance_id
    p["config"] = p.dataset + "|" + p.agent_config_id
    out = dict(runs=len(p), benchmarks=sorted(frames), models=int(p.model.nunique()), configs=int(p.config.nunique()))
    for c in ["waste_rate", "resolved"]:
        y = p[c]
        d = dict(benchmark=r2(y, p.benchmark), task=r2(y, p.task), model=r2(y, p.model), config=r2(y, p.config))
        d["task_within_benchmark"] = d["task"] - d["benchmark"]
        d["model_within_benchmark"] = r2(y, [p.benchmark, p.model]) - d["benchmark"]
        out[c] = d
    cell = p.groupby(["dataset", "config"]).agg(waste=("waste_rate", "mean"), resolve=("resolved", "mean")).reset_index()
    pooled = spearmanr(cell.waste, cell.resolve)
    within = {b: float(spearmanr(g.waste, g.resolve).statistic) for b, g in cell.groupby("dataset") if len(g) >= 3}
    # demeaned by dataset (removes dataset difficulty and dataset waste level)
    dm = cell.assign(w=cell.waste - cell.groupby("dataset").waste.transform("mean"),
                     s=cell.resolve - cell.groupby("dataset").resolve.transform("mean"))
    out["waste_vs_resolve_across_configs"] = dict(
        pooled_spearman=float(pooled.statistic), pooled_p=float(pooled.pvalue), n_cells=len(cell),
        within_dataset_spearman=within, dataset_demeaned_spearman=float(spearmanr(dm.w, dm.s).statistic))
    # configs of one model are not independent: collapse to (dataset, model), demean by dataset
    mc = p.groupby(["dataset", "model"]).agg(waste=("waste_rate", "mean"), resolve=("resolved", "mean")).reset_index()
    mc = mc.assign(w=mc.waste - mc.groupby("dataset").waste.transform("mean"),
                   s=mc.resolve - mc.groupby("dataset").resolve.transform("mean"))
    mm = mc.groupby("model")[["w", "s"]].mean()
    rho_m = spearmanr(mm.w, mm.s)
    out["waste_vs_resolve_across_configs"]["model_level"] = dict(
        n_models=len(mm), spearman=float(rho_m.statistic), p=float(rho_m.pvalue))
    # portability: does a model's waste rank carry across benchmarks?
    port = {}
    for b1, b2 in combinations(sorted(frames), 2):
        m1 = frames[b1].groupby("model").waste_rate.mean()
        m2 = frames[b2].groupby("model").waste_rate.mean()
        sh = sorted(set(m1.index) & set(m2.index))
        if len(sh) >= 4:
            port[f"{b1}~{b2}"] = dict(models=sh, spearman=float(spearmanr(m1[sh], m2[sh]).statistic))
    out["model_waste_portability"] = port
    return out


# ---------------------------------------------------------------- C. agent changes
UPGRADES = {  # (dataset, older config, newer config): model upgrade within a family, same scaffold
    "rebench": [("swelike-py/claude-opus-4-6-tools-2026", "swelike-py/claude-opus-4-7-tools-2026"),
                ("swelike-py/claude-opus-4-7-tools-2026", "swelike-py/claude-opus-4-8-tools-2026"),
                ("swelike-py/claude-opus-4-8-tools-2026", "swelike-py/claude-opus-5-high-tools-2026"),
                ("swelike-py/glm-47-tools-no-demo", "swelike-py/glm-51-tools-no-demo"),
                ("swelike-py/glm-51-tools-no-demo", "swelike-py/glm-52-fix"),
                ("swelike-py/deepseek-v32-tools-no-demo", "swelike-py/deepseek-v4-pro-tools-no-demo"),
                ("swelike-py/gpt-54-2026-03-05-medium-tools-2026", "swelike-py/gpt-55-2026-04-23-medium-tools-2026"),
                ("swelike-py/gpt-55-2026-04-23-medium-tools-2026", "swelike-py/gpt-56-sol-medium-tools-2026")],
    "rebench_ml": [("qwen3.5-35b-a3b", "qwen3.6-35b-a3b")],
    "tb2": [("Terminus2__GLM-4.7", "Terminus2__GLM-5")],
}
EFFORT_ORDER = {"low": 0, "medium": 1, "high": 2, "xhigh": 3}
SAME_TASKS = [("rebench", "cli"), ("rebench_ml", "cli_ml"), ("tb2", "tb2h")]  # dataset pairs sharing tasks


def effort_of(cfg, eff):
    if isinstance(eff, str) and eff in EFFORT_ORDER:
        return eff
    m = re.search(r"(low|medium|xhigh|high)", cfg)
    return m.group(1) if m else None


def scaffold_of(cfg):
    return cfg.split("/")[0].split("__")[0].lower()


def pair_stats(A, B, rng, hard):
    tasks = sorted(set(A.instance_id) & set(B.instance_id))
    ga = A[A.instance_id.isin(tasks)].groupby("instance_id")[["waste_rate", "resolved"]].mean().loc[tasks]
    gb = B[B.instance_id.isin(tasks)].groupby("instance_id")[["waste_rate", "resolved"]].mean().loc[tasks]
    d = (gb - ga).values  # per-task differences (task-paired)
    boot = np.array([d[rng.integers(0, len(d), len(d))].mean(0) for _ in range(1000)])
    hmask = np.array([t in hard for t in tasks])
    res = dict(tasks=len(tasks), waste_a=float(ga.waste_rate.mean()), waste_b=float(gb.waste_rate.mean()),
               resolve_a=float(ga.resolved.mean()), resolve_b=float(gb.resolved.mean()),
               d_waste=float(d[:, 0].mean()), d_waste_lo=float(np.percentile(boot[:, 0], 2.5)), d_waste_hi=float(np.percentile(boot[:, 0], 97.5)),
               d_resolve=float(d[:, 1].mean()), d_resolve_lo=float(np.percentile(boot[:, 1], 2.5)), d_resolve_hi=float(np.percentile(boot[:, 1], 97.5)),
               d_waste_hard=float(d[hmask, 0].mean()), d_waste_easy=float(d[~hmask, 0].mean()))
    return res


def agent_changes(frames, rng):
    rows = []
    cfg_tab = []
    for t, f in frames.items():
        u = f[["agent_config_id", "model", "reasoning_effort"]].drop_duplicates("agent_config_id") if "reasoning_effort" in f \
            else f[["agent_config_id", "model"]].drop_duplicates("agent_config_id").assign(reasoning_effort=None)
        for _, x in u.iterrows():
            cfg_tab.append(dict(dataset=t, cfg=x.agent_config_id, model=x.model,
                                effort=effort_of(x.agent_config_id, x.reasoning_effort), scaffold=scaffold_of(x.agent_config_id)))
    ct = pd.DataFrame(cfg_tab)
    groups = {t: {t} for t in frames}
    for a, b in SAME_TASKS:
        groups[a] = groups[b] = {a, b}
    seen = set()
    for _, x in ct.iterrows():
        for _, y in ct.iterrows():
            if (x.dataset, x.cfg) >= (y.dataset, y.cfg) or y.dataset not in groups[x.dataset] or x.model != y.model:
                continue
            ex, ey = (x.effort if pd.notna(x.effort) else None), (y.effort if pd.notna(y.effort) else None)
            if x.scaffold == y.scaffold and ex and ey and ex != ey:
                kind = "effort"
                lo, hi = (x, y) if EFFORT_ORDER[ex] < EFFORT_ORDER[ey] else (y, x)
            elif x.scaffold != y.scaffold and (ex == ey or not ex or not ey):
                kind = "scaffold"
                lo, hi = x, y
            elif x.scaffold == y.scaffold and ex == ey and x.dataset == y.dataset:
                kind = "replicate"  # placebo: same model, scaffold and effort, independent leaderboard entries
                # (ds-v4-pro-or differs in API provider, OpenRouter vs DeepSeek's own; reported as such)
                lo, hi = x, y
            else:
                continue
            seen.add((lo.dataset, lo.cfg, hi.dataset, hi.cfg, kind))
    for t, pairs in UPGRADES.items():
        for a, b in pairs:
            seen.add((t, a, t, b, "model upgrade"))
    for da, ca, db, cb, kind in sorted(seen):
        A = frames[da][frames[da].agent_config_id == ca]
        B = frames[db][frames[db].agent_config_id == cb]
        both = pd.concat([A, B])
        ease = both.groupby("instance_id").resolved.mean().sort_values(kind="stable")
        hard = set(ease.index[: len(ease) // 2])
        s = pair_stats(A, B, rng, hard)
        rows.append(dict(kind=kind, dataset_a=da, config_a=ca, dataset_b=db, config_b=cb, model=A.model.iloc[0], **s))
    return pd.DataFrame(rows)


def summarize_changes(ch):
    out = {}
    for kind, g in list(ch.groupby("kind")) + [("all agent changes", ch[ch.kind != "replicate"])]:
        sig = (g.d_waste_lo > 0) | (g.d_waste_hi < 0)
        rho = spearmanr(g.d_waste, g.d_resolve) if len(g) >= 4 else None
        out[kind] = dict(pairs=len(g), share_waste_change_significant=float(sig.mean()),
                         median_abs_d_waste=float(g.d_waste.abs().median()),
                         median_abs_d_waste_hard_minus_easy=float((g.d_waste_hard - g.d_waste_easy).abs().median()),
                         spearman_d_waste_vs_d_resolve=None if rho is None else dict(rho=float(rho.statistic), p=float(rho.pvalue)))
    return out


# ---------------------------------------------------------------- D. task share within one config
def within_config_task_share(r):
    """Median over configs of the task share (vs attempt residual) inside one config, one-way ANOVA."""
    s = r.n_steps.clip(lower=1)
    cols = dict(waste_rate=r.waste_rate, waste_no_overflow=(r.n_wasted - r.n_output_overflow) / s,
                waste_error_types=(r.n_format_error + r.n_exact_repeat + r.n_repeated_error + r.n_redundant_view) / s,
                output_overflow=r.n_output_overflow / s, resolved=r.resolved)
    out = {}
    for name, y in cols.items():
        vals = []
        for _, g in r.assign(y=y).groupby("agent_config_id"):
            n = g.groupby("instance_id").size()
            g = g[g.instance_id.isin(n[n >= 2].index)]
            if g.instance_id.nunique() < 10:
                continue
            m = g.groupby("instance_id").y.agg(["mean", "size"])
            mse = ((g.y - g.groupby("instance_id").y.transform("mean")) ** 2).sum() / (len(g) - len(m))
            msb = (m["size"] * (m["mean"] - g.y.mean()) ** 2).sum() / (len(m) - 1)
            vt = max((msb - mse) / m["size"].mean(), 0)
            vals.append(vt / (vt + mse) if vt + mse > 0 else np.nan)
        out[name] = dict(median=float(np.nanmedian(vals)), configs=len(vals))
    return out


# ---------------------------------------------------------------- figures
def fig_components(VC, path):
    keys = [k for k, *_ in DATASETS if k in VC and VC[k]["configs"] > 1]
    labels = {k: lab for k, _, lab in DATASETS}
    comp = [("config", "Config (model + scaffold)"), ("task", "Task"), ("interaction", "Config × task"), ("residual", "Attempt-to-attempt")]
    panels = [("robust_rank", "Waste, v1 detectors"), ("robust_rank_v2", "Waste, v2 detectors"), ("resolved", "Pass / fail")]
    panels = [pn for pn in panels if all(pn[0] in VC[k] for k in keys)]
    fig, axes = plt.subplots(1, len(panels), figsize=(4.6 * len(panels) + 1.5, 0.52 * len(keys) + 1.6), sharey=True)
    for ax, (var, title) in zip(axes, panels):
        for i, k in enumerate(keys):
            p = VC[k][var]["point"]
            if "interaction_plus_residual" in p:
                p = dict(p, interaction=0.0, residual=p["interaction_plus_residual"])
            left = 0
            for j, (c, _) in enumerate(comp):
                w = p.get(c, 0)
                ax.barh(i, w, left=left, color=C[j], height=0.62, edgecolor="white", linewidth=2)
                if c in ("config", "task") and w >= 0.08:
                    ax.text(left + w / 2, i, f"{w:.2f}", ha="center", va="center", fontsize=8, color="white" if c == "config" else INK)
                left += w
        ax.set_title(title, fontsize=11, color=INK, loc="left")
        ax.set_xlim(0, 1)
        ax.set_xticks([0, 0.25, 0.5, 0.75, 1])
        ax.tick_params(colors=INK2, labelsize=8.5)
        for s in ["top", "right"]:
            ax.spines[s].set_visible(False)
        for s in ["left", "bottom"]:
            ax.spines[s].set_color("#cccccc")
        ax.set_xlabel("share of variance (waste rank-transformed)" if var != "resolved" else "share of variance", fontsize=9, color=INK2)
    axes[0].set_yticks(range(len(keys)))
    axes[0].set_yticklabels([labels[k] + ("\n(1 attempt: last two merged)" if VC[k]["attempts_per_cell"] == 1 else "") for k in keys],
                            fontsize=9, color=INK)
    axes[0].invert_yaxis()
    handles = [plt.Rectangle((0, 0), 1, 1, color=C[j]) for j in range(4)]
    fig.legend(handles, [c[1] for c in comp], loc="lower center", ncol=4, frameon=False, fontsize=9)
    fig.suptitle("Waste varies by agent; success varies by task", fontsize=12, color=INK, x=0.02, ha="left")
    fig.tight_layout(rect=(0, 0.07, 1, 0.95))
    fig.savefig(path, dpi=200)
    plt.close(fig)


def fig_changes(ch, path, xlim=(-8, 8)):
    fig, ax = plt.subplots(figsize=(6.4, 5.3))
    off = ch[(100 * ch.d_waste < xlim[0]) | (100 * ch.d_waste > xlim[1])]
    n_kind = ch.kind.value_counts()
    note = "Off scale (model upgrades):\n" + "\n".join(
        f"{o.config_b.split('/')[-1].replace('-tools-no-demo', '')}: waste {100 * o.d_waste:+.0f}, resolve {100 * o.d_resolve:+.0f} pts"
        for _, o in off.iterrows())
    if len(off):
        ax.text(0.02, 0.02, note, transform=ax.transAxes, fontsize=7.5, color=INK2, va="bottom")
    ch = ch.drop(off.index)
    kinds = [("effort", "Effort level"), ("scaffold", "Scaffold / harness"), ("model upgrade", "Model upgrade"),
             ("replicate", "Same agent, rerun (placebo)")]
    for j, (k, lab) in enumerate(kinds):
        g = ch[ch.kind == k]
        ax.errorbar(100 * g.d_waste, 100 * g.d_resolve, xerr=[100 * (g.d_waste - g.d_waste_lo), 100 * (g.d_waste_hi - g.d_waste)],
                    fmt="o", ms=7, color=C[j], ecolor=C[j], elinewidth=1, alpha=0.9, label=f"{lab} ({n_kind.get(k, 0)})",
                    markeredgecolor="white", markeredgewidth=1.5)
    ax.axhline(0, color="#999999", lw=0.8)
    ax.axvline(0, color="#999999", lw=0.8)
    ax.set_xlim(*xlim)
    ax.set_ylim(100 * ch.d_resolve.min() - 7, 100 * ch.d_resolve.max() + 2)
    ax.set_xlabel("change in waste rate (points of actions); bars = 95% CI", fontsize=9, color=INK2)
    ax.set_ylabel("change in resolve rate (points)", fontsize=9, color=INK2)
    ax.tick_params(colors=INK2, labelsize=8.5)
    for s in ["top", "right"]:
        ax.spines[s].set_visible(False)
    ax.legend(frameon=False, fontsize=8.5, loc="upper center", bbox_to_anchor=(0.5, -0.13), ncol=2)
    ax.set_title("Changing the agent moves its waste", fontsize=11, color=INK, loc="left")
    fig.tight_layout()
    fig.savefig(path, dpi=200)
    plt.close(fig)


def main(data, results):
    out_dir = os.path.join(results, "agent_level")
    os.makedirs(out_dir, exist_ok=True)
    frames, VC = {}, {}
    for tag, src, label in DATASETS:
        r = load(data, results, src)
        frames[tag] = r
        VC[tag] = dict(label=label, **var_components(r, np.random.default_rng(0)))
        # robustness: rank-transformed waste (outlier-proof) and without configs wasting >25% of actions
        rr = r.assign(waste_rank=r.waste_rate.rank(pct=True))
        cw = r.groupby("agent_config_id").waste_rate.mean()
        VC[tag]["robust_rank"] = var_components(rr, np.random.default_rng(0), cols=("waste_rank",))["waste_rank"]
        # length control: rank waste with a linear fit on log run length removed
        x = np.log1p(rr.n_steps)
        rr["waste_rank_len"] = rr.waste_rank - np.polyval(np.polyfit(x, rr.waste_rank, 1), x)
        VC[tag]["robust_rank_length_removed"] = dict(corr_with_log_steps=float(np.corrcoef(x, rr.waste_rank)[0, 1]),
                                                     **var_components(rr, np.random.default_rng(0), cols=("waste_rank_len",))["waste_rank_len"])
        # detector audit: output_overflow flags were not waste (0/15 and 0/20 precision); drop them
        rr["waste_rank_no_overflow"] = ((rr.n_wasted - rr.n_output_overflow) / rr.n_steps.clip(lower=1)).rank(pct=True)
        VC[tag]["robust_rank_no_overflow"] = var_components(rr, np.random.default_rng(0), cols=("waste_rank_no_overflow",))["waste_rank_no_overflow"]
        # second label pass (full context, results/labelling_recheck): only format errors (0.94) and
        # exact repeats (1.00) keep high precision; timeouts and redundant views drop to 0.32 and 0.66
        rr["waste_rank_high_precision"] = ((rr.n_format_error + rr.n_exact_repeat) / rr.n_steps.clip(lower=1)).rank(pct=True)
        VC[tag]["robust_rank_high_precision"] = var_components(rr, np.random.default_rng(0), cols=("waste_rank_high_precision",))["waste_rank_high_precision"]
        # v2 detectors (held-out precision 0.91 vs 0.79 for v1, results/labelling_v2), final set
        if "n_wasted2_final" in rr:
            rr["waste_rank_v2"] = (rr.n_wasted2_final / rr.n_steps.clip(lower=1)).rank(pct=True)
            VC[tag]["robust_rank_v2"] = var_components(rr, np.random.default_rng(0), cols=("waste_rank_v2",))["waste_rank_v2"]
        if (cw > 0.25).any() and (cw <= 0.25).sum() > 2:
            VC[tag]["robust_drop_heavy"] = dict(dropped=sorted(cw[cw > 0.25].index),
                                                **var_components(r[r.agent_config_id.isin(cw[cw <= 0.25].index)], np.random.default_rng(0), cols=("waste_rate",))["waste_rate"])
        print(label, VC[tag]["configs"], "cfgs", VC[tag]["tasks"], "tasks", VC[tag]["attempts_per_cell"], "att")
        for rk in ["robust_rank", "robust_rank_length_removed", "robust_rank_no_overflow", "robust_rank_high_precision", "robust_rank_v2", "robust_drop_heavy"]:
            if rk in VC[tag]:
                print("    ", rk, {k: f"{v:.2f} [{VC[tag][rk]['ci95'][k][0]:.2f},{VC[tag][rk]['ci95'][k][1]:.2f}]" for k, v in VC[tag][rk]["point"].items()})
        for c in ["waste_rate", "resolved"]:
            print("   ", c, {k: f"{v:.2f} [{VC[tag][c]['ci95'][k][0]:.2f},{VC[tag][c]['ci95'][k][1]:.2f}]" for k, v in VC[tag][c]["point"].items()})
    json.dump(VC, open(os.path.join(out_dir, "variance_components.json"), "w"), indent=1)
    fig_components(VC, os.path.join(out_dir, "fig_variance_components.png"))

    WC = {t: within_config_task_share(frames[t]) for t in ["rebench", "rebench_ml", "cli", "cli_ml", "tb2", "tb2h", "oh"]}
    json.dump(WC, open(os.path.join(out_dir, "within_config_task_share.json"), "w"), indent=1)
    print("within-config task share", {t: {k: round(v["median"], 2) for k, v in w.items()} for t, w in WC.items()})
    multi = {t: frames[t] for t in ["rebench", "rebench_ml", "cli", "cli_ml", "tb2", "tb2h"]}
    BF = benchmark_factor(multi)
    json.dump(BF, open(os.path.join(out_dir, "benchmark_factor.json"), "w"), indent=1)
    print("benchmark factor", json.dumps({k: BF[k] for k in ["waste_rate", "resolved", "waste_vs_resolve_across_configs"]}, indent=0))
    print("portability", {k: round(v["spearman"], 2) for k, v in BF["model_waste_portability"].items()})

    ch = agent_changes({t: frames[t] for t in ["rebench", "rebench_ml", "cli", "cli_ml", "tb2", "tb2h"]}, np.random.default_rng(0))
    ch.to_csv(os.path.join(out_dir, "agent_changes.csv"), index=False, float_format="%.4f")
    S = summarize_changes(ch)
    json.dump(S, open(os.path.join(out_dir, "agent_changes_summary.json"), "w"), indent=1)
    fig_changes(ch, os.path.join(out_dir, "fig_agent_changes.png"))
    pd.set_option("display.width", 250)
    print(ch[["kind", "config_a", "config_b", "tasks", "waste_a", "waste_b", "d_waste_lo", "d_waste_hi", "d_resolve", "d_waste_hard", "d_waste_easy"]].round(3).to_string(index=False))
    print(json.dumps(S, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:3])
