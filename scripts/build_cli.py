"""Build data/cli_{steps,runs}.parquet (and cli_ml_*) from the SWE-rebench agentic-CLI
trajectories: Claude Code, Codex CLI, Cursor CLI and Junie, each run 5x per task.

Usage: uv run python scripts/build_cli.py data/raw_rebench data [py|ml]
  py (default): python_spring2026 -> data/cli_{steps,runs}.parquet
  ml:           multilingual_2026_07 -> data/cli_ml_{steps,runs}.parquet
Same per-step labels and run summaries as build_rebench.py; only the trace converter
differs (src/drw/cli.py).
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
from drw.cli import steps_from_cli  # noqa: E402
from drw.waste import label_run  # noqa: E402

SCAFFOLDS = ["claude-code", "codex", "cursor", "junie"]
SUBSETS = {"py": ("py-*.parquet", "cli"), "ml": ("ml-*.parquet", "cli_ml")}
META_CLI = META + ["scaffold"]


def process(row):
    traj = json.loads(row["trajectory"])
    return summarize(row, traj, label_run(steps_from_cli(traj, row["scaffold"])), META_CLI)


def main(raw, out, subset="py"):
    pattern, tag = SUBSETS[subset]
    step_rows, run_rows = [], []
    with Pool(4) as pool:
        for f in sorted(glob.glob(os.path.join(raw, pattern))):
            df = pd.read_parquet(f, columns=META_CLI + ["trajectory"])
            df = df[df.scaffold.isin(SCAFFOLDS)]
            for srows, run in pool.imap_unordered(process, df.to_dict("records"), chunksize=8):
                step_rows.extend(srows)
                run_rows.append(run)
            print(os.path.basename(f), len(run_rows), flush=True)
    # imap_unordered returns rows in nondeterministic order; sort so seeded bootstraps reproduce
    steps = pd.DataFrame(step_rows).sort_values(["trajectory_id", "step"], kind="stable").reset_index(drop=True)
    steps.to_parquet(os.path.join(out, f"{tag}_steps.parquet"), index=False)
    runs = pd.DataFrame(run_rows).sort_values(["agent_config_id", "trajectory_id"], kind="stable").reset_index(drop=True)
    runs.to_parquet(os.path.join(out, f"{tag}_runs.parquet"), index=False)
    print("runs", len(runs), "steps", len(step_rows), "configs", runs.agent_config_id.nunique())
    print(runs.groupby("agent_config_id").agg(n=("resolved", "size"), resolved=("resolved", "mean"),
                                              steps=("n_steps", "mean"), wasted=("n_wasted", "sum"), st=("n_steps", "sum")))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "py")
