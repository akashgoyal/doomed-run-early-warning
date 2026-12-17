"""Fresh, held-out label sample for evaluating the v2 detectors (src/drw/waste.py, label_run_v2).

The v2 rules were designed on the 413 earlier audit steps, so they are evaluated here on new
steps. Runs used in either earlier audit are excluded, and the seed is new (31).

Strata, per benchmark (SWE-bench Verified, SWE-rebench, vendor CLIs):
  v2:<type>   up to 8 steps per v2 waste type (primary type)
  v2:none     50 steps that v2 does not flag (main recall estimate)
  v1_only     15 steps that v1 flags and v2 does not (is v2 dropping real waste?)

Each item is rendered with the whole run up to the step (the packet format of
scripts/build_label_recheck.py). Flags and strata are written only to key.json.

Usage: uv run python scripts/sample_v2_labelling.py data/raw data/raw_rebench results/labelling_v2 <packet_dir>
"""
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from build_label_recheck import packet  # noqa: E402
from sample_cli_labelling import CLI, raw_rows  # noqa: E402
from sample_for_labelling import swebench_runs  # noqa: E402
from drw.cli import steps_from_cli  # noqa: E402
from drw.rebench import steps_from_rebench  # noqa: E402
from drw.waste import WASTE_ORDER_V2, label_run, label_run_v2  # noqa: E402

SEED = 31
PER_TYPE, NONE, V1_ONLY = 8, 50, 15
N_CHUNKS = 17
R = os.path.join(os.path.dirname(__file__), "..", "results")


def used_runs():
    u = set()
    for sub in ["labelling", "labelling_cli"]:
        for k in json.load(open(os.path.join(R, sub, "key.json")))["key"].values():
            u.add((k["bench"], k["run"]))
    return u


def pools(runs, bench):
    flagged = {w: [] for w in WASTE_ORDER_V2}
    none, v1_only = [], []
    for run_id, steps in runs:
        for k, s in enumerate(steps):
            if s.get("is_last") and s["kind"] == "submit":
                continue
            x = (bench, run_id, k)
            if s["wasted2"]:
                flagged[s["waste2_primary"]].append(x)
            elif s["wasted"]:
                v1_only.append(x)
            else:
                none.append(x)
    return flagged, none, v1_only


def main(raw_swe, raw_reb, out, packet_dir):
    rng = random.Random(SEED)
    used = used_runs()
    os.makedirs(out, exist_ok=True)
    os.makedirs(packet_dir, exist_ok=True)
    runs = {}
    swe = [(rid, label_run_v2(st)) for rid, st in swebench_runs(raw_swe, rng, n_runs=400) if ("swebench", rid) not in used][:250]
    reb = [(r["agent_config_id"] + "/" + r["trajectory_id"], label_run_v2(label_run(steps_from_rebench(json.loads(r["trajectory"])))))
           for r in raw_rows(raw_reb, "py-*.parquet", ["swelike-py"], rng, 5)]
    reb = [x for x in reb if ("rebench", x[0]) not in used][:250]
    cli = [(r["agent_config_id"] + "/" + r["trajectory_id"], label_run_v2(label_run(steps_from_cli(json.loads(r["trajectory"]), r["scaffold"]))))
           for r in raw_rows(raw_reb, "py-*.parquet", CLI, rng, 10)[:400] + raw_rows(raw_reb, "ml-*.parquet", CLI, rng, 3)[:200]]
    cli = [x for x in cli if ("cli", x[0]) not in used][:400]
    picked, pool_sizes = [], {}
    for bench, rr in [("swebench", swe), ("rebench", reb), ("cli", cli)]:
        for rid, st in rr:
            runs[(bench, rid)] = st
        fl, none, v1 = pools(rr, bench)
        pool_sizes[bench] = dict(runs=len(rr), flagged={w: len(v) for w, v in fl.items()}, none=len(none), v1_only=len(v1))
        for w, lst in fl.items():
            rng.shuffle(lst)
            picked += [(x, "v2:" + w) for x in lst[:PER_TYPE]]
        rng.shuffle(none)
        picked += [(x, "v2:none") for x in none[:NONE]]
        rng.shuffle(v1)
        picked += [(x, "v1_only") for x in v1[:V1_ONLY]]
    rng.shuffle(picked)
    key, texts = {}, []
    for i, ((bench, rid, k), stratum) in enumerate(picked):
        iid = f"V{i:03d}"
        st = runs[(bench, rid)]
        s = st[k]
        key[iid] = dict(bench=bench, run=rid, step=k, stratum=stratum, kind=s["kind"],
                        v1={w: bool(s[f"w_{w}"]) for w in ["format_error", "exact_repeat", "repeated_error", "redundant_view", "timeout", "output_overflow"]},
                        v2={w: bool(s[f"w2_{w}"]) for w in WASTE_ORDER_V2})
        texts.append(packet(iid, st, k))
    json.dump(dict(seed=SEED, key=key, pool_sizes=pool_sizes), open(os.path.join(out, "key.json"), "w"), indent=1)
    for c in range(N_CHUNKS):
        open(os.path.join(packet_dir, f"chunk_{c:02d}.md"), "w").write("\n\n".join(texts[c::N_CHUNKS]))
    from collections import Counter
    print(len(key), "items", json.dumps(pool_sizes))
    print(Counter((v["bench"], v["stratum"]) for v in key.values()))


if __name__ == "__main__":
    main(*sys.argv[1:5])
