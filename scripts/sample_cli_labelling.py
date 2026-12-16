"""Second blind labelling sample: agentic-CLI steps, plus steps flagged only by the
per-file redundancy variant.

Strata (shuffled together, flags hidden from the labeller):
  cli:<type>     15 CLI steps per waste type (primary type, main rule), Python + multilingual
  cli:unflagged  60 CLI steps no detector flags (main rule and per-file variant)
  pf_only:<bench> 10 steps each from swebench, rebench and cli that the per-file variant
                 flags but the main rule does not

Each item shows the 4 previous steps, the step itself, and neutral lookups: an earlier
identical command; the earlier step whose output shares the most lines with this output, and
the edits made since then. Same labelling rule as results/labelling (docs/decisions.md).

Usage: uv run python scripts/sample_cli_labelling.py data/raw data/raw_rebench results/labelling_cli
"""
import glob
import json
import os
import random
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from sample_for_labelling import clip, render, swebench_runs  # noqa: E402
from drw.cli import steps_from_cli  # noqa: E402
from drw.rebench import steps_from_rebench  # noqa: E402
from drw.waste import WASTE_ORDER, _lines, label_run  # noqa: E402

SEED = 11
PER_TYPE, UNFLAGGED, PF_ONLY = 15, 60, 10
CLI = ["claude-code", "codex", "cursor", "junie"]


def overlap_lookup(steps, k):
    L = _lines(steps[k]["obs"])
    if len(L) < 3:
        return []
    best, bj = 0.0, None
    for j in range(k):
        o = len(L & _lines(steps[j]["obs"])) / len(L)
        if o > best:
            best, bj = o, j
    if bj is None or best < 0.3:
        return []
    edits = [f"[{j}] {clip(steps[j]['cmd'], 90)}" for j in range(bj + 1, k) if steps[j]["kind"] == "edit"]
    return [f"earlier output sharing the most lines with this output: step {bj} ({best:.0%} of these lines), "
            f"command {clip(steps[bj]['cmd'], 90)!r}; edits since then: " + ("; ".join(edits[-6:]) if edits else "none")]


def raw_rows(raw, pattern, scaffolds, rng, n_files):
    fs = sorted(glob.glob(os.path.join(raw, pattern)))
    rows = []
    for f in rng.sample(fs, n_files):
        df = pd.read_parquet(f, columns=["trajectory_id", "agent_config_id", "scaffold", "trajectory"])
        rows += df[df.scaffold.isin(scaffolds)].to_dict("records")
    rng.shuffle(rows)
    return rows


def pools(runs, bench):
    flagged = {w: [] for w in WASTE_ORDER}
    unflagged, pf_only = [], []
    for run_id, steps in runs:
        for k, s in enumerate(steps):
            if s.get("is_last") and s["kind"] == "submit":
                continue
            x = ((bench, run_id, k), steps, s)
            if s["wasted"]:
                flagged[s["waste_primary"]].append(x)
            elif s["w_redundant_view_pf"]:
                pf_only.append(x)
            else:
                unflagged.append(x)
    return flagged, unflagged, pf_only


def main(raw_swe, raw_reb, out):
    rng = random.Random(SEED)
    os.makedirs(out, exist_ok=True)
    cli_runs = [(r["agent_config_id"] + "/" + r["trajectory_id"], label_run(steps_from_cli(json.loads(r["trajectory"]), r["scaffold"])))
                for r in raw_rows(raw_reb, "py-*.parquet", CLI, rng, 10)[:500] + raw_rows(raw_reb, "ml-*.parquet", CLI, rng, 3)[:300]]
    fc, uc, pc = pools(cli_runs, "cli")
    reb_runs = [(r["agent_config_id"] + "/" + r["trajectory_id"], label_run(steps_from_rebench(json.loads(r["trajectory"]))))
                for r in raw_rows(raw_reb, "py-*.parquet", ["swelike-py"], rng, 4)[:200]]
    _, _, pr = pools(reb_runs, "rebench")
    _, _, ps = pools(swebench_runs(raw_swe, rng, n_runs=200), "swebench")
    picked = []
    for w, lst in fc.items():
        rng.shuffle(lst)
        picked += [(x, "cli:" + w) for x in lst[:PER_TYPE]]
    rng.shuffle(uc)
    picked += [(x, "cli:unflagged") for x in uc[:UNFLAGGED]]
    for b, lst in [("swebench", ps), ("rebench", pr), ("cli", pc)]:
        rng.shuffle(lst)
        picked += [(x, "pf_only:" + b) for x in lst[:PF_ONLY]]
    rng.shuffle(picked)
    items, key = [], {}
    for i, ((item, steps, s), stratum) in enumerate(picked):
        iid = f"C{i:03d}"
        it = dict(id=iid, **render(steps, item[2]))
        it["lookups"] += overlap_lookup(steps, item[2])
        items.append(it)
        key[iid] = dict(bench=item[0], run=item[1], step=item[2], stratum=stratum, kind=s["kind"],
                        flags={w: bool(s[f"w_{w}"]) for w in WASTE_ORDER + ["redundant_view_pf"]})
    pool_sizes = dict(cli=dict(flagged={w: len(v) for w, v in fc.items()}, unflagged=len(uc), pf_only=len(pc)),
                      rebench=dict(pf_only=len(pr)), swebench=dict(pf_only=len(ps)))
    json.dump(dict(key=key, pool_sizes=pool_sizes), open(os.path.join(out, "key.json"), "w"), indent=1)
    with open(os.path.join(out, "items.jsonl"), "w") as f:
        for it in items:
            f.write(json.dumps(it) + "\n")
    with open(os.path.join(out, "items.md"), "w") as f:
        for it in items:
            f.write(f"### {it['id']} (step {it['step']}, edits so far: {it['edits_so_far']})\n")
            for c in it["context"]:
                f.write(f"- [{c['step']}] `{c['cmd']}` -> {c['out']!r}\n")
            for lk in it["lookups"]:
                f.write(f"- (lookup) {lk}\n")
            f.write(f"- **NOW** `{it['cmd']}`\n- **OUT** {it['out']!r}\n\n")
    print(len(items), "items", json.dumps(pool_sizes))
    print(pd.Series([v["stratum"] for v in key.values()]).value_counts().to_string())


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
