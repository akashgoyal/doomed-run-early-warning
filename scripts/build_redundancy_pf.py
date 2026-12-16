"""Per-file-reset variant of the redundancy detector (`w_redundant_view_pf`, see src/drw/waste.py).

Re-labels every run from raw and writes the steps it flags to data/{tag}_pf.parquet
(keys + step), leaving the main tables untouched. Also checks that the main
redundant_view counts per run are reproduced exactly.

Usage: uv run python scripts/build_redundancy_pf.py data/raw data/raw_rebench data [tags...]
  tags: swebench rebench rebench_ml cli cli_ml (default: all)
"""
import glob
import json
import os
import sys
from multiprocessing import Pool

import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from build_dataset import messages_of  # noqa: E402
from drw.cli import steps_from_cli  # noqa: E402
from drw.parse import load_traj, steps_from_messages  # noqa: E402
from drw.rebench import steps_from_rebench  # noqa: E402
from drw.waste import label_run  # noqa: E402

CLI = ["claude-code", "codex", "cursor", "junie"]
REB = {"rebench": ("py-*.parquet", ["swelike-py"]), "rebench_ml": ("ml-*.parquet", ["swelike"]),
       "cli": ("py-*.parquet", CLI), "cli_ml": ("ml-*.parquet", CLI)}


def summarize(steps):
    return sum(s["w_redundant_view"] for s in steps), [k for k, s in enumerate(steps) if s["w_redundant_view_pf"]]


def swe_job(args):
    sub, iid, path = args
    try:
        steps = label_run(steps_from_messages(messages_of(load_traj(path))))
    except Exception:
        return None
    n_main, pf = summarize(steps)
    return dict(submission=sub, instance_id=iid), n_main, pf, len(steps)


def reb_job(row):
    traj = json.loads(row["trajectory"])
    conv = steps_from_cli(traj, row["scaffold"]) if row["scaffold"] in CLI else steps_from_rebench(traj)
    steps = label_run(conv)
    n_main, pf = summarize(steps)
    return dict(trajectory_id=row["trajectory_id"]), n_main, pf, len(steps)


def collect(results, runs, keys, tag, out):
    rows, chk = [], []
    for r in results:
        if r is None:
            continue
        key, n_main, pf, n = r
        chk.append(dict(**key, n_main_new=n_main, n_pf=len(pf)))
        rows.extend(dict(**key, step=k) for k in pf)
    chk = pd.DataFrame(chk).merge(runs[keys + ["n_redundant_view", "n_steps"]], on=keys, how="inner")
    bad = (chk.n_main_new != chk.n_redundant_view).sum()
    print(tag, "runs", len(chk), "main-rule mismatches", int(bad), "main flags", int(chk.n_redundant_view.sum()),
          "per-file flags", int(chk.n_pf.sum()), flush=True)
    assert bad == 0
    pd.DataFrame(rows, columns=keys + ["step"]).sort_values(keys + ["step"]).to_parquet(
        os.path.join(out, f"{tag}_pf.parquet"), index=False)


def main(raw, raw_reb, out, tags):
    with Pool(4) as pool:
        if "swebench" in tags:
            runs = pd.read_parquet(os.path.join(out, "runs.parquet"))
            want = set(zip(runs.submission, runs.instance_id))
            from drw.parse import find_runs
            best = {}
            for sub, iid, p in find_runs(raw):
                if (sub, iid) in want and ((sub, iid) not in best or p.endswith(".traj.json")):
                    best[(sub, iid)] = (sub, iid, p)
            res = pool.imap_unordered(swe_job, sorted(best.values()), chunksize=32)
            collect(res, runs, ["submission", "instance_id"], "swebench", out)
        for tag in [t for t in tags if t in REB]:
            pattern, scaf = REB[tag]
            runs = pd.read_parquet(os.path.join(out, f"{tag}_runs.parquet"))
            res = []
            for f in sorted(glob.glob(os.path.join(raw_reb, pattern))):
                df = pd.read_parquet(f, columns=["trajectory_id", "scaffold", "trajectory"])
                df = df[df.scaffold.isin(scaf)]
                res.extend(pool.imap_unordered(reb_job, df.to_dict("records"), chunksize=8))
            collect(res, runs, ["trajectory_id"], tag, out)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:] or ["cli", "cli_ml", "rebench", "rebench_ml", "swebench"])
