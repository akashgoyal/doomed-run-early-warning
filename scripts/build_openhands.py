"""Build data/oh_{steps,runs,pf}.parquet from nebius/SWE-rebench-openhands-trajectories (one model,
Qwen3-Coder-480B-A35B, OpenHands v0.54; 6,306 tasks with 7+ attempts each). The revision is pinned in
data/openhands_commit.txt. This is the corpus used by arXiv 2610.05572 and 2610.35971.

Same per-step labels and run summaries as the other datasets (scripts/build_rebench.py); only the
converter differs (src/drw/openhands.py). Runs that ended in an infrastructure error (API timeout,
runtime error, unknown) are dropped and counted in data/oh_dropped.csv. Hitting the iteration limit
and OpenHands' own stuck-in-loop stop are agent outcomes and kept (as failures unless resolved).

Usage: uv run python scripts/build_openhands.py data/raw_openhands data
"""
import os
import sys
from multiprocessing import Pool

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from build_rebench import META, summarize  # noqa: E402
from drw.openhands import steps_from_openhands  # noqa: E402
from drw.waste import label_run  # noqa: E402

CONFIG = "openhands/qwen3-coder-480b-a35b"
MODEL = "qwen3-coder-480b-a35b"
AGENT_EXITS = ("submit", "RuntimeError: Agent reached maximum iteration", "AgentStuckInLoopError")


def process(row):
    st = row["exit_status"] or "unknown"
    if not st.startswith(AGENT_EXITS):
        return None, dict(trajectory_id=row["trajectory_id"], instance_id=row["instance_id"], reason=st[:80])
    meta = dict(programming_language="python", trajectory_id=row["trajectory_id"], instance_id=row["instance_id"],
                agent_config_id=CONFIG, canonical_model=MODEL, reasoning_effort=None, run_index=None,
                resolved=bool(row["resolved"]), exit_status=st.split(":")[0])
    labelled = label_run(steps_from_openhands(list(row["trajectory"])))
    srows, run = summarize(meta, {"usage": {}}, labelled, META)
    pf = [dict(trajectory_id=row["trajectory_id"], step=k) for k, s in enumerate(labelled) if s["w_redundant_view_pf"]]
    return (srows, run, pf), None


def main(raw, out):
    f = pq.ParquetFile(os.path.join(raw, "trajectories.parquet"))
    cols = ["trajectory_id", "instance_id", "trajectory", "exit_status", "resolved"]
    tmp = os.path.join(out, "oh_steps.parquet.tmp")
    writer = None
    runs, pfs, dropped = [], [], []
    with Pool(4) as pool:
        for g in range(f.metadata.num_row_groups):
            rows = f.read_row_group(g, columns=cols).to_pylist()
            srows = []
            for ok, bad in pool.imap(process, rows, chunksize=16):
                if bad:
                    dropped.append(bad)
                    continue
                srows.extend(ok[0])
                runs.append(ok[1])
                pfs.extend(ok[2])
            t = pa.Table.from_pandas(pd.DataFrame(srows), preserve_index=False)
            writer = writer or pq.ParquetWriter(tmp, t.schema)
            writer.write_table(t.cast(writer.schema))
            print("row group", g, "runs", len(runs), "dropped", len(dropped), flush=True)
    writer.close()
    # sort steps by run (deterministic output) without holding Python dicts
    steps = pq.read_table(tmp).to_pandas().sort_values(["trajectory_id", "step"], kind="stable")
    steps.to_parquet(os.path.join(out, "oh_steps.parquet"), index=False)
    os.remove(tmp)
    runs = pd.DataFrame(runs).sort_values(["instance_id", "trajectory_id"], kind="stable")
    runs["run_index"] = runs.groupby("instance_id").cumcount()
    runs.reset_index(drop=True).to_parquet(os.path.join(out, "oh_runs.parquet"), index=False)
    pd.DataFrame(pfs, columns=["trajectory_id", "step"]).sort_values(["trajectory_id", "step"]).to_parquet(
        os.path.join(out, "oh_pf.parquet"), index=False)
    pd.DataFrame(dropped).sort_values(["instance_id", "trajectory_id"]).to_csv(os.path.join(out, "oh_dropped.csv"), index=False)
    print("runs", len(runs), "steps", len(steps), "dropped", len(dropped), "resolve", runs.resolved.mean())


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
