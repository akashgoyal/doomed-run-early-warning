"""Build data/tb2_{steps,runs}.parquet from Terminal-Bench 2.0 Terminus-2 leaderboard trials
(8 models, one common scaffold, 89 tasks x 5 attempts). Same per-step labels and run
summaries as build_rebench.py; only the trace converter differs (src/drw/tb2.py).

Usage: uv run python scripts/build_tb2.py data/raw_tb2 data
Dropped and counted in data/tb2_dropped.csv: trials without a trajectory.json, trials that ended in an\ninfrastructure error (sandbox, verifier or test-copy failures). Agent timeouts whose verifier never\nran are kept as failures (scored 0, as on the leaderboard).
"""
import glob
import json
import os
import sys
from multiprocessing import Pool

import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from build_rebench import META, summarize  # noqa: E402
from drw.tb2 import steps_from_tb2  # noqa: E402
from drw.waste import label_run  # noqa: E402

AGENT_EXITS = {"completed", "AgentTimeoutError"}  # anything else is an infrastructure failure, not an agent outcome


def _model(cfg_dir):
    for line in open(os.path.join(cfg_dir, "metadata.yaml")):
        if line.strip().startswith("- model_name:"):
            return line.split(":", 1)[1].strip().strip("\"'")
    return os.path.basename(cfg_dir)


def process(args):
    trial, cfg, model = args
    res = json.load(open(os.path.join(trial, "result.json")))
    tpath = os.path.join(trial, "agent", "trajectory.json")
    if not os.path.exists(tpath):
        return None, dict(agent_config_id=cfg, instance_id=res["task_name"], reason="no_trajectory")
    exc0 = (res.get("exception_info") or {}).get("exception_type") or "completed"
    rew0 = ((res.get("verifier_result") or {}).get("rewards") or {}).get("reward")
    if exc0 not in AGENT_EXITS or (rew0 is None and exc0 == "completed"):
        # an agent timeout with no verifier run is scored 0, as on the leaderboard
        return None, dict(agent_config_id=cfg, instance_id=res["task_name"], reason=f"infra:{exc0}" if exc0 not in AGENT_EXITS else "no_reward")
    traj = json.load(open(tpath))
    rew = ((res.get("verifier_result") or {}).get("rewards") or {}).get("reward")
    exc = (res.get("exception_info") or {}).get("exception_type")
    ar = res.get("agent_result") or {}
    fm = traj.get("final_metrics") or {}
    tin = ar.get("n_input_tokens") or fm.get("total_prompt_tokens") or 0
    tout = ar.get("n_output_tokens") or fm.get("total_completion_tokens") or 0
    row = dict(programming_language="shell", trajectory_id=f"{cfg}/{res['trial_name']}", instance_id=res["task_name"],
               agent_config_id=cfg, canonical_model=model, reasoning_effort=None, run_index=None,
               resolved=bool(rew is not None and float(rew) >= 1.0), exit_status=exc or "completed")
    fake = {"usage": {"cost_usd": ar.get("cost_usd") or fm.get("total_cost_usd"), "tokens": {"total": (tin + tout) or None},
                      "model_calls": sum(1 for e in traj["steps"] if e.get("source") == "agent")}}
    labelled = label_run(steps_from_tb2(traj))
    srows, run = summarize(row, fake, labelled, META)
    pf = [dict(trajectory_id=row["trajectory_id"], step=k) for k, s in enumerate(labelled) if s["w_redundant_view_pf"]]
    run.update(tokens_in=tin or None, tokens_out=tout or None, started_at=res.get("started_at"),
               verifier_ran=rew is not None)
    return (srows, run, pf), None


def main(raw, out):
    jobs = []
    for cfg_dir in sorted(glob.glob(os.path.join(raw, "submissions/terminal-bench/2.0/*"))):
        cfg, model = os.path.basename(cfg_dir), _model(cfg_dir)
        for trial in sorted(glob.glob(os.path.join(cfg_dir, "*", "*", "result.json"))):
            jobs.append((os.path.dirname(trial), cfg, model))
    step_rows, run_rows, pf_rows, dropped = [], [], [], []
    with Pool(4) as pool:
        for ok, bad in pool.imap_unordered(process, jobs, chunksize=8):
            if bad:
                dropped.append(bad)
                continue
            step_rows.extend(ok[0])
            run_rows.append(ok[1])
            pf_rows.extend(ok[2])
    runs = pd.DataFrame(run_rows).sort_values(["agent_config_id", "instance_id", "started_at", "trajectory_id"], kind="stable")
    runs["run_index"] = runs.groupby(["agent_config_id", "instance_id"]).cumcount()
    runs = runs.reset_index(drop=True)
    steps = pd.DataFrame(step_rows).sort_values(["trajectory_id", "step"], kind="stable").reset_index(drop=True)
    steps.to_parquet(os.path.join(out, "tb2_steps.parquet"), index=False)
    runs.to_parquet(os.path.join(out, "tb2_runs.parquet"), index=False)
    pd.DataFrame(pf_rows, columns=["trajectory_id", "step"]).sort_values(["trajectory_id", "step"]).to_parquet(
        os.path.join(out, "tb2_pf.parquet"), index=False)  # per-file redundancy variant (see build_redundancy_pf.py)
    pd.DataFrame(dropped).to_csv(os.path.join(out, "tb2_dropped.csv"), index=False)
    print("trials", len(jobs), "runs", len(runs), "dropped", len(dropped), "steps", len(steps), "configs", runs.agent_config_id.nunique())


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
