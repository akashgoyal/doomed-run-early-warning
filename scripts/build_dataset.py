"""Build data/steps.parquet and data/runs.parquet from data/raw.

Usage: uv run python scripts/build_dataset.py data/raw data
"""
import json
import os
import sys
from multiprocessing import Pool

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from drw.parse import find_runs, labels_for_submission, load_traj, steps_from_messages  # noqa: E402
from drw.waste import WASTE_ORDER, label_run  # noqa: E402

OUT_WEIGHT = 4.0  # output chars weighted ~4x input chars, roughly matching API price ratios


def messages_of(d: dict) -> list[dict]:
    if "messages" in d:
        return d["messages"]
    if "history" in d:  # older trajectory layout
        return d["history"]
    if "trajectory" in d:
        out = []
        for t in d["trajectory"]:
            out.append({"role": "assistant", "content": t.get("response") or t.get("thought", "")})
            out.append({"role": "user", "content": t.get("observation", "")})
        return out
    raise KeyError("no messages")


def process(args):
    sub, iid, path = args
    try:
        d = load_traj(path)
        steps = label_run(steps_from_messages(messages_of(d)))
    except Exception as e:
        return None, dict(submission=sub, instance_id=iid, parse_error=repr(e)[:200])
    info = d.get("info") or {}
    stats = info.get("model_stats") or {}
    n = len(steps)
    w = [s["prompt_chars"] + OUT_WEIGHT * s["thought_chars"] for s in steps]
    tot_w = sum(w) or 1.0
    rows = []
    carried = 0.0
    for k, s in enumerate(steps):
        remaining = n - k - 1
        if s["wasted"]:
            carried += (s["thought_chars"] + s["obs_chars"]) * remaining
        rows.append(
            dict(
                submission=sub, instance_id=iid, step=k, n_steps=n, kind=s["kind"], cmd=(s["cmd"] or "")[:300],
                returncode=s["returncode"], obs_chars=s["obs_chars"], thought_chars=s["thought_chars"],
                prompt_chars=s["prompt_chars"], weight=w[k], wasted=s["wasted"], waste_primary=s["waste_primary"],
                **{f"w_{x}": s[f"w_{x}"] for x in WASTE_ORDER},
            )
        )
    cost = stats.get("instance_cost")
    direct = sum(wk for wk, s in zip(w, steps) if s["wasted"]) / tot_w
    run = dict(
        submission=sub, instance_id=iid, n_steps=n, cost=cost, api_calls=stats.get("api_calls"),
        exit_status=info.get("exit_status"), has_patch=bool((info.get("submission") or "").strip()),
        n_wasted=sum(s["wasted"] for s in steps),
        waste_cost_share_direct=direct,
        waste_cost_share_upper=min(1.0, direct + carried / tot_w),
        total_chars_weight=tot_w,
        **{f"n_{x}": sum(s[f"w_{x}"] for s in steps) for x in WASTE_ORDER},
    )
    return rows, run


def main(raw, out):
    # v0.0.0 submissions use an older SWE-agent-style format and partial labels: excluded (see docs/decisions.md)
    runs_in = [r for r in find_runs(raw) if "mini-v0.0.0" not in r[0] and r[0] != "20260219_mini-v2.0.0_gpt-5-2-codex"]
    # one trajectory per (submission, instance): prefer .traj.json
    best = {}
    for sub, iid, p in runs_in:
        key = (sub, iid)
        if key not in best or p.endswith(".traj.json"):
            best[key] = (sub, iid, p)
    jobs = sorted(best.values())
    print(len(jobs), "trajectories", flush=True)
    step_rows, run_rows = [], []
    with Pool(4) as pool:
        for i, (rows, run) in enumerate(pool.imap_unordered(process, jobs, chunksize=32)):
            if rows:
                step_rows.extend(rows)
            run_rows.append(run)
            if i % 5000 == 0:
                print(i, flush=True)
    runs = pd.DataFrame(run_rows)
    os.makedirs(out, exist_ok=True)
    pd.DataFrame(step_rows).to_parquet(os.path.join(out, "steps.parquet"), index=False)
    del step_rows
    labels = {}
    for sub in runs.submission.unique():
        for iid, r in labels_for_submission(os.path.join(raw, sub)).items():
            labels[(sub, iid)] = r
    runs["resolved"] = [labels.get((s, i)) for s, i in zip(runs.submission, runs.instance_id)]
    meta = {}
    for sub in runs.submission.unique():
        p = os.path.join(raw, sub, "_submission.json")
        if os.path.exists(p):
            m = json.load(open(p))
            meta[sub] = dict(model=(m.get("tags") or {}).get("model_display") or (m.get("info") or {}).get("name"),
                             scaffold_version=(m.get("info") or {}).get("mini-swe-agent_version"),
                             reported_resolved_pct=(m.get("info") or {}).get("resolved"))
    for col in ["model", "scaffold_version", "reported_resolved_pct"]:
        runs[col] = runs.submission.map(lambda s: meta.get(s, {}).get(col))
    runs.to_parquet(os.path.join(out, "runs.parquet"), index=False)
    print("runs", len(runs), "labelled", runs.resolved.notna().sum(), "parse_errors", runs.get("parse_error", pd.Series(dtype=str)).notna().sum())


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
