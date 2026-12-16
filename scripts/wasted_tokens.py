"""Wasted tokens per run: exact where the logs have per-call token counts, estimated elsewhere.

Exact (Terminal-Bench 2, tags tb2 and tb2h). Harbor's ATIF trajectories carry, for each model call,
prompt tokens, completion tokens and cached tokens. A wasted step (src/drw/waste.py) costs:
  direct   the tokens of the call that produced it: its input and output tokens (a call that issued
           several tool calls is split evenly among them);
  carried  the tokens the step added to the context (the growth of the next call's input, split among
           the call's steps by characters), re-read by every later call until the context is reset
           (summarization or truncation: the next call's input falls below 70% of the current one).
  upper = direct + carried, capped at the run's total.
Input tokens are normalised across harnesses: when cached_tokens > prompt_tokens, the harness reports
prompt_tokens without the cache (Anthropic style), so input = prompt + cached; cache-creation tokens
reported separately (extra.cache_creation_input_tokens) are added.

Estimated (all datasets; the only option for SWE-rebench, the vendor CLIs and SWE-bench Verified,
whose logs have token totals per run but not per call). The run's reported input tokens are shared
among steps by prompt characters, its output tokens by the agent's visible output characters:
  wasted_in  = T_in  * sum_wasted(prompt_chars)  / sum(prompt_chars)
  wasted_out = T_out * sum_wasted(thought_chars) / sum(thought_chars)
  carried    = T_in  * carried_chars / sum(prompt_chars)
Totals: SWE-rebench and CLIs from the logged usage (input + cached + cache creation; output incl.
reasoning). SWE-bench Verified: summed per-call usage where the log has it (mini-SWE-agent v2.0),
otherwise characters / CHARS_PER_TOKEN, measured with the gpt-oss tokenizer (o200k) on a sample of
these logs (no reasoning tokens in that case: a lower bound). On Terminal-Bench both the exact and
the estimated numbers are computed, which measures the estimator's error.

Price-weighted shares use relative prices uncached input 1, cached input 0.1, output 5 (Anthropic's
ratios; OpenAI and Google output/input ratios are 6-8), reported next to the raw token shares.

Usage: uv run python scripts/wasted_tokens.py data results
"""
import glob
import json
import os
import re
import sys
from multiprocessing import Pool

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from drw.tb2 import steps_from_tb2  # noqa: E402
from drw.tb2_tools import steps_from_tools  # noqa: E402
from drw.waste import label_run  # noqa: E402

P_CACHED, P_OUT = 0.1, 5.0
RESET = 0.7
CHARS_PER_TOKEN = None  # set by calibrate()
RAW_TB2 = "data/raw_tb2/submissions/terminal-bench/2.0"


# ------------------------------------------------------------------ exact (Terminal-Bench 2)
def call_tokens(m):
    """(input, cached, output) for one ATIF step's metrics, or None if missing/zero."""
    if not isinstance(m, dict):
        return None
    pt, ct, ca = m.get("prompt_tokens"), m.get("completion_tokens"), m.get("cached_tokens") or 0
    if pt is None or ct is None:
        return None
    extra = m.get("extra") if isinstance(m.get("extra"), dict) else {}
    inp = pt + ca if ca > pt else pt
    inp += extra.get("cache_creation_input_tokens") or 0
    if inp + ct == 0:
        return None
    return float(inp), float(min(ca, inp)), float(ct)


def exact_run(args):
    tid, path = args
    traj = json.load(open(path))
    ev = [e for e in traj.get("steps") or [] if isinstance(e, dict)]
    keystrokes = any(tc.get("function_name") == "bash_command" for e in ev for tc in (e.get("tool_calls") or []))
    steps = label_run(steps_from_tb2(traj) if keystrokes else steps_from_tools(traj))
    # map steps to model calls: Terminus-2 makes one step per agent turn, the tool converter one per tool call
    calls, owner = [], []
    for e in ev:
        if e.get("source") != "agent":
            continue
        n = 1 if keystrokes else len(e.get("tool_calls") or [])
        calls.append(call_tokens(e.get("metrics")))
        owner += [len(calls) - 1] * n
    if len(owner) != len(steps):
        return dict(trajectory_id=tid, map_ok=False)
    have = [c is not None for c in calls]
    cov = float(np.mean(have)) if calls else 0.0
    C = np.array([c if c else (0.0, 0.0, 0.0) for c in calls]).reshape(-1, 3)
    inp, cac, out = C[:, 0], C[:, 1], C[:, 2]
    T_in, T_cac, T_out = inp.sum(), cac.sum(), out.sum()
    cost_call = (inp - cac) + P_CACHED * cac + P_OUT * out
    nsteps = np.bincount(owner, minlength=len(calls)) if owner else np.zeros(len(calls))
    # context growth caused by each call, and how many later calls re-read it before a reset
    nc = len(calls)
    delta = np.zeros(nc)
    later = np.zeros(nc)
    for c in range(nc - 1):
        if have[c] and have[c + 1] and inp[c + 1] >= RESET * inp[c]:
            delta[c] = max(0.0, inp[c + 1] - inp[c])
    run_len = 0
    for c in range(nc - 2, -1, -1):  # later[c] = calls after c up to the next reset
        nxt_reset = not (have[c] and have[c + 1] and inp[c + 1] >= RESET * inp[c])
        run_len = 0 if nxt_reset else run_len + 1
        later[c] = run_len
    cf = T_cac / T_in if T_in else 0.0
    p_carried = (1 - cf) + P_CACHED * cf  # later re-reads are mostly served from cache where the harness caches
    w = dict(din=0.0, dcac=0.0, dout=0.0, dcost=0.0, carried=0.0)
    chars = np.array([s["thought_chars"] + s["obs_chars"] for s in steps], float)
    call_chars = np.bincount(owner, weights=chars, minlength=nc) if owner else np.zeros(nc)
    for k, s in enumerate(steps):
        if not s["wasted"]:
            continue
        c = owner[k]
        f = 1.0 / nsteps[c]
        w["din"] += inp[c] * f
        w["dcac"] += cac[c] * f
        w["dout"] += out[c] * f
        w["dcost"] += cost_call[c] * f
        share = chars[k] / call_chars[c] if call_chars[c] > 0 else f
        w["carried"] += delta[c] * share * later[c]
    T = T_in + T_out
    T_cost = cost_call.sum()
    direct = w["din"] + w["dout"]
    # the character-share estimator, on the same runs, from run totals only
    pc = np.array([s["prompt_chars"] for s in steps], float)
    tc = np.array([s["thought_chars"] for s in steps], float)
    wm = np.array([s["wasted"] for s in steps], bool)
    est = estimate_from_chars(pc, tc, chars, wm, T_in, T_out, T_cac)
    return dict(trajectory_id=tid, map_ok=True, coverage=cov, n_calls=nc, tok_in=T_in, tok_cached=T_cac, tok_out=T_out,
                wasted_in=w["din"], wasted_cached=w["dcac"], wasted_out=w["dout"], wasted_direct=direct,
                wasted_carried=w["carried"], wasted_upper=min(T_in + T_out, direct + w["carried"]),
                share_direct=direct / T if T else np.nan, share_upper=min(1.0, (direct + w["carried"]) / T) if T else np.nan,
                cost_share_direct=w["dcost"] / T_cost if T_cost else np.nan,
                cost_share_upper=min(1.0, (w["dcost"] + w["carried"] * p_carried) / T_cost) if T_cost else np.nan,
                **{f"est_{k}": v for k, v in est.items()})


# ------------------------------------------------------------------ estimate from characters
def estimate_from_chars(pc, tc, chars, wm, T_in, T_out, T_cac):
    """Share a run's token totals among steps by characters (see module docstring)."""
    n = len(pc)
    spc, stc = pc.sum(), tc.sum()
    w_in = T_in * pc[wm].sum() / spc if spc else 0.0
    w_out = T_out * tc[wm].sum() / stc if stc else 0.0
    later = (n - 1 - np.arange(n)).astype(float)
    carried_chars = (chars[wm] * later[wm]).sum()
    carried = T_in * carried_chars / spc if spc else 0.0
    T = T_in + T_out
    cf = T_cac / T_in if T_in else 0.0
    p_in = (1 - cf) + P_CACHED * cf
    T_cost = T_in * p_in + P_OUT * T_out
    d = w_in + w_out
    return dict(wasted_in=w_in, wasted_out=w_out, wasted_direct=d, wasted_carried=carried,
                wasted_upper=min(T, d + carried),
                share_direct=d / T if T else np.nan, share_upper=min(1.0, (d + carried) / T) if T else np.nan,
                cost_share_direct=(w_in * p_in + P_OUT * w_out) / T_cost if T_cost else np.nan,
                cost_share_upper=min(1.0, (w_in * p_in + P_OUT * w_out + carried * p_in) / T_cost) if T_cost else np.nan)


def estimate_runs(steps, totals, id_col="trajectory_id"):
    """Apply estimate_from_chars to every run in a steps table, given per-run totals (tok_in, tok_out, tok_cached)."""
    rows = []
    tot = totals.set_index(id_col)
    for tid, g in steps.groupby(id_col, sort=False):
        if tid not in tot.index:
            continue
        t = tot.loc[tid]
        g = g.sort_values("step")
        est = estimate_from_chars(g.prompt_chars.values.astype(float), g.thought_chars.values.astype(float),
                                  (g.thought_chars + g.obs_chars).values.astype(float), g.wasted.values.astype(bool),
                                  float(t.tok_in), float(t.tok_out), float(t.tok_cached))
        rows.append({id_col: tid, "tok_in": t.tok_in, "tok_cached": t.tok_cached, "tok_out": t.tok_out,
                     "totals_source": t.totals_source, **est})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ token totals for the estimated datasets
USAGE_RE = re.compile(r'"usage"\s*:\s*\{')


def _usage(s):
    """The run-level usage object of a SWE-rebench trajectory (last "usage" key at top level)."""
    m = None
    for m in USAGE_RE.finditer(s):
        pass
    if m is None:
        return None
    obj, _ = json.JSONDecoder().raw_decode(s, m.end() - 1)
    return obj


def rebench_totals(f):
    df = pd.read_parquet(f, columns=["trajectory_id", "trajectory"])
    rows = []
    for tid, s in zip(df.trajectory_id, df.trajectory):
        u = _usage(s) or {}
        t = u.get("tokens") or {}
        inp = (t.get("input") or 0) + (t.get("cached_input") or 0) + (t.get("cache_creation") or 0)
        out = t.get("output") or 0
        if inp + out == 0:
            continue
        rows.append(dict(trajectory_id=tid, tok_in=float(inp), tok_cached=float(t.get("cached_input") or 0),
                         tok_out=float(out), totals_source="logged_usage"))
    return rows


def swebench_totals(path):
    """Summed per-call usage from a mini-SWE-agent trajectory, or None when the log has none."""
    t = json.load(open(path))
    tin = tout = tca = 0
    seen = False
    for m in t.get("messages") or []:
        u = (((m.get("extra") or {}).get("response") or {}).get("usage")) if isinstance(m, dict) else None
        if not isinstance(u, dict):
            continue
        seen = True
        tin += u.get("prompt_tokens") or 0
        tout += u.get("completion_tokens") or 0
        tca += ((u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0) or (u.get("cache_read_input_tokens") or 0)
        cc = u.get("cache_creation_input_tokens") or 0
        if cc and (u.get("prompt_tokens") or 0) < cc:  # Anthropic-style counts reported without the cache
            tin += cc
    if not seen or tin + tout == 0:
        return None
    return float(tin), float(min(tca, tin)), float(tout)


def _swb(args):
    sub, iid, path = args
    try:
        r = swebench_totals(path)
    except Exception:
        r = None
    return sub, iid, r


def calibrate(n_files=400, seed=0):
    """Characters per token of these logs under the gpt-oss (o200k) tokenizer."""
    from huggingface_hub import hf_hub_download
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(hf_hub_download("openai/gpt-oss-20b", "tokenizer.json"))
    files = sorted(glob.glob("data/raw/*/trajs/*/*.traj.json"))
    rng = np.random.default_rng(seed)
    pick = rng.choice(len(files), size=min(n_files, len(files)), replace=False)
    chars = toks = 0
    for i in pick:
        for m in json.load(open(files[i])).get("messages") or []:
            c = m.get("content") if isinstance(m, dict) else None
            if isinstance(c, list):
                c = "\n".join(x.get("text", "") for x in c if isinstance(x, dict))
            if isinstance(c, str) and c:
                chars += len(c)
                toks += len(tok.encode(c).ids)
    return chars / toks


# ------------------------------------------------------------------ main
def summarise(df, prefix=""):
    p = prefix
    tot_in, tot_out = df.tok_in.sum(), df.tok_out.sum()
    return dict(runs=int(len(df)), tokens_total=float(tot_in + tot_out), tokens_in=float(tot_in), tokens_out=float(tot_out),
                cached_share_of_input=float(df.tok_cached.sum() / tot_in) if tot_in else None,
                wasted_direct=float(df[f"{p}wasted_direct"].sum()), wasted_upper=float(df[f"{p}wasted_upper"].sum()),
                pooled_share_direct=float(df[f"{p}wasted_direct"].sum() / (tot_in + tot_out)),
                pooled_share_upper=float(df[f"{p}wasted_upper"].sum() / (tot_in + tot_out)),
                mean_run_share_direct=float(df[f"{p}share_direct"].mean()),
                mean_run_share_upper=float(df[f"{p}share_upper"].mean()),
                mean_run_cost_share_direct=float(df[f"{p}cost_share_direct"].mean()),
                mean_run_cost_share_upper=float(df[f"{p}cost_share_upper"].mean()),
                wasted_out_share_of_output=float(df[f"{p}wasted_out"].sum() / tot_out) if tot_out else None)


def main(data, out):
    global CHARS_PER_TOKEN
    R = {"prices": dict(uncached_input=1.0, cached_input=P_CACHED, output=P_OUT), "datasets": {}}
    per_run = []

    # exact: Terminal-Bench 2
    trial_dirs = {}
    for p in glob.glob(os.path.join(RAW_TB2, "*", "*", "*", "agent", "trajectory.json")):
        parts = p.split(os.sep)
        trial_dirs[f"{parts[-5]}/{parts[-3]}"] = p
    for tag in ["tb2", "tb2h"]:
        runs = pd.read_parquet(os.path.join(data, f"{tag}_runs.parquet"))
        jobs = [(t, trial_dirs[t]) for t in runs.trajectory_id if t in trial_dirs]
        with Pool(4) as pool:
            ex = pd.DataFrame(pool.map(exact_run, jobs, chunksize=8))
        ex = ex.merge(runs[["trajectory_id", "agent_config_id", "n_steps", "n_wasted"]], on="trajectory_id")
        ok = ex[ex.map_ok & (ex.coverage >= 0.95) & (ex.tok_in > 0)].copy()
        cov = dict(runs=int(len(runs)), mapped=int(ex.map_ok.sum()), exact=int(len(ok)),
                   exact_share=float(len(ok) / len(runs)),
                   configs_without_counts=sorted(set(runs.agent_config_id) - set(ok.agent_config_id)))
        d = dict(coverage=cov, exact=summarise(ok), estimate_on_same_runs=summarise(ok, "est_"))
        # estimator error at run level and per config
        d["estimator_check"] = dict(
            run_share_direct_spearman=float(ok.share_direct.corr(ok.est_share_direct, method="spearman")),
            run_share_direct_median_abs_err_pts=float(100 * (ok.share_direct - ok.est_share_direct).abs().median()),
            run_cost_share_direct_median_abs_err_pts=float(100 * (ok.cost_share_direct - ok.est_cost_share_direct).abs().median()),
            pooled_direct_ratio_est_over_exact=float(ok.est_wasted_direct.sum() / ok.wasted_direct.sum()),
            pooled_upper_ratio_est_over_exact=float(ok.est_wasted_upper.sum() / ok.wasted_upper.sum()),
            config_mean_share_direct_spearman=float(ok.groupby("agent_config_id")[["share_direct", "est_share_direct"]].mean()
                                                    .corr(method="spearman").iloc[0, 1]))
        R["datasets"][tag] = d
        ok["benchmark"], ok["method"] = tag, "exact"
        per_run.append(ok)
        print(tag, json.dumps(d["coverage"]), json.dumps(d["estimator_check"]))

    # estimated: SWE-rebench and vendor CLIs
    files = sorted(glob.glob(os.path.join(data, "raw_rebench", "*.parquet")))
    with Pool(4) as pool:
        tot = pd.DataFrame([r for rows in pool.map(rebench_totals, files) for r in rows]).drop_duplicates("trajectory_id")
    for tag in ["rebench", "rebench_ml", "cli", "cli_ml"]:
        runs = pd.read_parquet(os.path.join(data, f"{tag}_runs.parquet"))
        steps = pd.read_parquet(os.path.join(data, f"{tag}_steps.parquet"),
                                columns=["trajectory_id", "step", "prompt_chars", "thought_chars", "obs_chars", "wasted"])
        est = estimate_runs(steps, tot[tot.trajectory_id.isin(runs.trajectory_id)])
        est = est.merge(runs[["trajectory_id", "agent_config_id"]], on="trajectory_id")
        est = est.rename(columns={c: c for c in est.columns})
        R["datasets"][tag] = dict(coverage=dict(runs=int(len(runs)), with_totals=int(len(est))), estimate=summarise(est))
        est["benchmark"], est["method"] = tag, "estimate"
        per_run.append(est)
        print(tag, len(runs), len(est))

    # estimated: SWE-bench Verified (logged per-call usage where present, else tokenizer ratio)
    CHARS_PER_TOKEN = calibrate()
    R["chars_per_token_gpt_oss_tokenizer"] = CHARS_PER_TOKEN
    runs = pd.read_parquet(os.path.join(data, "runs.parquet"))
    okl = pd.read_csv(os.path.join(out, "per_submission.csv"))
    runs = runs[runs.submission.isin(okl[okl.label_ok].submission)]
    jobs = []
    for sub, iid in zip(runs.submission, runs.instance_id):
        p = os.path.join(data, "raw", sub, "trajs", iid, f"{iid}.traj.json")
        if os.path.exists(p):
            jobs.append((sub, iid, p))
    with Pool(4) as pool:
        logged = {(s, i): r for s, i, r in pool.map(_swb, jobs, chunksize=16) if r}
    steps = pd.read_parquet(os.path.join(data, "steps.parquet"),
                            columns=["submission", "instance_id", "step", "prompt_chars", "thought_chars", "obs_chars", "wasted"])
    steps["trajectory_id"] = steps.submission + "/" + steps.instance_id
    agg = steps.groupby("trajectory_id")[["prompt_chars", "thought_chars"]].sum()
    trows = []
    for sub, iid in zip(runs.submission, runs.instance_id):
        tid = f"{sub}/{iid}"
        if tid not in agg.index:
            continue
        if (sub, iid) in logged:
            tin, tca, tout = logged[(sub, iid)]
            src = "logged_usage"
        else:
            tin, tca, tout = agg.loc[tid, "prompt_chars"] / CHARS_PER_TOKEN, 0.0, agg.loc[tid, "thought_chars"] / CHARS_PER_TOKEN
            src = "tokenizer_estimate"
        trows.append(dict(trajectory_id=tid, tok_in=tin, tok_cached=tca, tok_out=tout, totals_source=src))
    est = estimate_runs(steps, pd.DataFrame(trows))
    est["agent_config_id"] = est.trajectory_id.str.split("/").str[0]
    R["datasets"]["swebench_verified"] = dict(
        coverage=dict(runs=int(len(runs)), with_logged_usage=int((est.totals_source == "logged_usage").sum()),
                      tokenizer_estimate=int((est.totals_source == "tokenizer_estimate").sum())),
        estimate=summarise(est), estimate_logged_usage_only=summarise(est[est.totals_source == "logged_usage"]))
    est["benchmark"], est["method"] = "swebench_verified", "estimate"
    per_run.append(est)

    # per-config table and per-run file
    cols = ["benchmark", "method", "agent_config_id", "trajectory_id", "tok_in", "tok_cached", "tok_out",
            "wasted_direct", "wasted_upper", "share_direct", "share_upper", "cost_share_direct", "cost_share_upper"]
    allr = pd.concat([d.reindex(columns=cols + ["totals_source", "est_share_direct"]) for d in per_run], ignore_index=True)
    allr.to_parquet(os.path.join(data, "wasted_tokens_runs.parquet"), index=False)
    g = allr.groupby(["benchmark", "agent_config_id"])
    cfg = pd.DataFrame(dict(
        method=g.method.first(), runs=g.size(),
        tokens_per_run_k=g.apply(lambda d: (d.tok_in + d.tok_out).mean() / 1e3),
        wasted_direct_per_run_k=g.wasted_direct.mean() / 1e3,
        wasted_upper_per_run_k=g.wasted_upper.mean() / 1e3,
        share_direct=g.share_direct.mean(), share_upper=g.share_upper.mean(),
        cost_share_direct=g.cost_share_direct.mean(), cost_share_upper=g.cost_share_upper.mean(),
        est_share_direct=g.est_share_direct.mean())).reset_index()
    cfg.to_csv(os.path.join(out, "wasted_tokens_per_config.csv"), index=False, float_format="%.4f")
    json.dump(R, open(os.path.join(out, "wasted_tokens.json"), "w"), indent=1)
    print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "estimator_check"} for k, v in R["datasets"].items()}, indent=1)[:6000])


if __name__ == "__main__":
    main(*sys.argv[1:3])
