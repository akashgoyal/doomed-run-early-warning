"""Agent-change quasi-experiment re-run with the v2 detectors and with the two high-precision
rules (format errors + exact repeats). Same pairs, same task-paired bootstrap (seed 0) as
scripts/agent_experiments.py; only the waste measure changes.

Usage: uv run python scripts/agent_changes_v2.py data results
"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
from agent_experiments import DATASETS, agent_changes, load, summarize_changes  # noqa: E402

TAGS = ["rebench", "rebench_ml", "cli", "cli_ml", "tb2", "tb2h"]


def main(data, results):
    src = {t: s for t, s, _ in DATASETS}
    base = {t: load(data, results, src[t]) for t in TAGS}
    out = {}
    for name, f in {"v1": lambda r: r.n_wasted, "v2_final": lambda r: r.n_wasted2_final,
                    "high_precision": lambda r: r.n_format_error + r.n_exact_repeat}.items():
        frames = {t: r.assign(waste_rate=f(r) / r.n_steps.clip(lower=1)) for t, r in base.items()}
        ch = agent_changes(frames, np.random.default_rng(0))
        ch.to_csv(os.path.join(results, "agent_level", f"agent_changes_{name}.csv"), index=False, float_format="%.4f")
        out[name] = S = summarize_changes(ch)
        rep = ch[ch.kind == "replicate"]
        out[name]["replicate_pairs"] = rep[["config_a", "config_b", "d_waste", "d_waste_lo", "d_waste_hi"]].to_dict("records")
        print(name, {k: (v["pairs"], round(v["share_waste_change_significant"], 2)) for k, v in S.items() if isinstance(v, dict) and "pairs" in v})
        print(rep[["config_a", "config_b", "d_waste", "d_waste_lo", "d_waste_hi"]].round(4).to_string(index=False))
    json.dump(out, open(os.path.join(results, "agent_level", "agent_changes_v2.json"), "w"), indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:3])
