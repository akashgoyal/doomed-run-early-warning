"""Check that the customer tool (drw.analyze) gives the same per-run v2_final counts as the research
pipeline (data/*_v2.parquet), on a seeded sample of real runs in each input format.

    uv run python scripts/check_analyze.py [--n 40]
"""
import argparse
import glob
import json
import os
import random
import sys

import pandas as pd
import pyarrow.parquet as pq

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from drw.analyze import analyze_file, analyze_steps, to_steps  # noqa: E402


def check(name, pairs):
    bad = [(rid, a, b) for rid, a, b in pairs if a != b]
    print(f"{name}: {len(pairs) - len(bad)}/{len(pairs)} runs match", *(f"  {x}" for x in bad[:5]), sep="\n")
    return not bad


def main(n):
    rng = random.Random(0)
    ok = True
    # mini-SWE-agent (SWE-bench Verified)
    v2 = pd.read_parquet("data/swebench_v2.parquet").set_index(["submission", "instance_id"]).n_wasted2_final
    keys = rng.sample(sorted(v2.index), n)
    pairs = []
    for sub, iid in keys:
        p = f"data/raw/{sub}/trajs/{iid}/{iid}.traj.json"
        if os.path.exists(p):
            pairs.append((f"{sub}/{iid}", analyze_file(p, "mini")[0]["summary"]["n_wasted"], int(v2[(sub, iid)])))
    ok &= check("mini (swebench)", pairs)
    # Harbor ATIF (Terminal-Bench 2: Terminus keystrokes and tool-call harnesses)
    for tag in ("tb2", "tb2h"):
        v2 = pd.read_parquet(f"data/{tag}_v2.parquet").set_index("trajectory_id").n_wasted2_final
        by_trial = {t.split("/")[-1]: t for t in v2.index}
        files = sorted(glob.glob("data/raw_tb2/submissions/terminal-bench/2.0/*/*/*/agent/trajectory.json"))
        files = [f for f in files if f.split("/")[-3] in by_trial]
        pairs = []
        for p in rng.sample(files, min(n, len(files))):
            tid = by_trial[p.split("/")[-3]]
            pairs.append((tid, analyze_file(p, "atif")[0]["summary"]["n_wasted"], int(v2[tid])))
        ok &= check(f"atif ({tag})", pairs)
    # OpenHands messages
    v2 = pd.read_parquet("data/oh_v2.parquet").set_index("trajectory_id").n_wasted2_final
    t = pq.ParquetFile("data/raw_openhands/trajectories.parquet").read_row_group(0, columns=["trajectory_id", "trajectory"])
    rows = [r for r in t.to_pylist() if r["trajectory_id"] in v2.index]
    pairs = [(r["trajectory_id"], analyze_steps(to_steps(list(r["trajectory"]), "openhands"))["summary"]["n_wasted"],
              int(v2[r["trajectory_id"]])) for r in rng.sample(rows, min(n, len(rows)))]
    ok &= check("openhands", pairs)
    print("ALL MATCH" if ok else "MISMATCH")
    return 0 if ok else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=40)
    sys.exit(main(ap.parse_args().n))
