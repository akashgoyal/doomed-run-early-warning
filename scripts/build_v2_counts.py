"""Run-level counts for the v2 detectors (src/drw/waste.py, label_run_v2) on every dataset.

Reuses each dataset's own build script unchanged. Its `label_run` is wrapped so v2 runs right
after v1 on the same steps, and its `process` is wrapped so the v2 counts are added to each run
row. The build writes to a scratch directory. From that output this script keeps the run keys plus
the v2 columns as data/<tag>_v2.parquet, and checks that the rebuilt v1 columns match the
committed data/<tag>_runs.parquet.

Usage: uv run python scripts/build_v2_counts.py <scratch_dir> [tag ...]
"""
import importlib
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from drw.waste import WASTE_ORDER_V2, label_run, label_run_v2  # noqa: E402

# tag -> (module, args after (raw, out), raw dir, runs file, key columns)
JOBS = {
    "swebench": ("build_dataset", [], "data/raw", "runs.parquet", ["submission", "instance_id"]),
    "rebench": ("build_rebench", ["py"], "data/raw_rebench", "rebench_runs.parquet", ["trajectory_id"]),
    "rebench_ml": ("build_rebench", ["ml"], "data/raw_rebench", "rebench_ml_runs.parquet", ["trajectory_id"]),
    "cli": ("build_cli", ["py"], "data/raw_rebench", "cli_runs.parquet", ["trajectory_id"]),
    "cli_ml": ("build_cli", ["ml"], "data/raw_rebench", "cli_ml_runs.parquet", ["trajectory_id"]),
    "tb2": ("build_tb2", ["terminus"], "data/raw_tb2", "tb2_runs.parquet", ["trajectory_id"]),
    "tb2h": ("build_tb2", ["harness"], "data/raw_tb2", "tb2h_runs.parquet", ["trajectory_id"]),
    "oh": ("build_openhands", [], "data/raw_openhands", "oh_runs.parquet", ["trajectory_id"]),
}
V2_COLS = ["n_wasted2", "n_wasted2_final"] + [f"n2_{w}" for w in WASTE_ORDER_V2]
# v2_final drops rerun_unchanged, which failed on the held-out label sample (results/labelling_v2)
V2_FINAL = [w for w in WASTE_ORDER_V2 if w != "rerun_unchanged"]
_MOD = None
_LAST = {}


def _label(steps):
    steps = label_run_v2(label_run(steps))
    _LAST.clear()
    _LAST.update(n_wasted2=sum(s["wasted2"] for s in steps),
                 n_wasted2_final=sum(any(s[f"w2_{w}"] for w in V2_FINAL) for s in steps),
                 **{f"n2_{w}": sum(s[f"w2_{w}"] for s in steps) for w in WASTE_ORDER_V2})
    return steps


def _process(arg):
    out = _MOD._orig_process(arg)
    # the build scripts return (rows, run), (srows, run) or ((srows, run, pf), None)
    run = None
    if isinstance(out, tuple) and len(out) == 2 and isinstance(out[1], dict):
        run = out[1]
    elif isinstance(out, tuple) and len(out) == 2 and isinstance(out[0], tuple):
        run = out[0][1]
    if run is not None and out[0] is not None:
        run.update(_LAST)
    return out


def main(scratch, tags):
    global _MOD
    for tag in tags:
        mod_name, extra, raw, runs_file, keys = JOBS[tag]
        _MOD = importlib.import_module(mod_name)
        _MOD.label_run = _label
        if not hasattr(_MOD, "_orig_process"):
            _MOD._orig_process = _MOD.process
        _MOD.process = _process
        out = os.path.join(scratch, tag)
        os.makedirs(out, exist_ok=True)
        _MOD.main(raw, out, *extra)
        new = pd.read_parquet(os.path.join(out, runs_file))
        old = pd.read_parquet(os.path.join("data", runs_file))
        m = old.merge(new[keys + ["n_wasted", "n_steps"] + V2_COLS], on=keys, how="left", suffixes=("", "_new"))
        same = (m.n_wasted == m.n_wasted_new).mean()
        print(tag, "runs", len(old), "matched", int(m.n_wasted2.notna().sum()), "v1 n_wasted identical share", round(same, 4),
              "waste v1", round(old.n_wasted.sum() / old.n_steps.sum(), 4), "v2", round(m.n_wasted2.sum() / m.n_steps.sum(), 4),
              "v2_final", round(m.n_wasted2_final.sum() / m.n_steps.sum(), 4), flush=True)
        m[keys + V2_COLS].to_parquet(os.path.join("data", f"{tag}_v2.parquet"), index=False)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:] or list(JOBS))
