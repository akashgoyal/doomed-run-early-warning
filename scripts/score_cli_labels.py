"""Score the second blind label set (results/labelling_cli): detector precision on agentic-CLI
steps, CLI miss rate and recall, precision of the steps only the per-file redundancy variant
flags, and how many misses from the first audit (results/labelling) the per-file variant catches.

Writes results/labelling_cli/scores.json.
Usage: uv run python scripts/score_cli_labels.py data/raw data/raw_rebench
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from review_labels import load_run  # noqa: E402
from score_labels import rate, wilson  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..", "results")
TYPES = ["format_error", "exact_repeat", "repeated_error", "redundant_view", "timeout", "output_overflow"]


def load_labels(d, files):
    lab = {}
    for f in files:
        p = os.path.join(d, f)
        if os.path.exists(p):
            for line in open(p):
                r = json.loads(line)
                lab[r["id"]] = r["wasted"]
    return lab


def recall(pool, prec, miss_pools):
    """Pool-weighted recall: true waste among flagged / (that + estimated waste among unflagged)."""
    tp = sum(pool[t] * prec[t] for t in pool)
    fn = sum(n * r for n, r in miss_pools)
    return round(tp / (tp + fn), 3) if tp + fn else None


def main(raw_swe, raw_reb):
    d = os.path.join(ROOT, "labelling_cli")
    K = json.load(open(os.path.join(d, "key.json")))
    key, pools = K["key"], K["pool_sizes"]
    lab = load_labels(d, ["labels.jsonl"])
    by = {}
    for i, k in key.items():
        by.setdefault(k["stratum"], []).append(lab[i])
    R = {"strata": {s: rate(v) for s, v in sorted(by.items())}}
    pf_all = sum((by[f"pf_only:{b}"] for b in ["swebench", "rebench", "cli"]), [])
    R["pf_only_all"] = rate(pf_all)
    for mode in ["strict", "lenient"]:
        prec = {t: R["strata"][f"cli:{t}"][f"rate_{mode}"] for t in TYPES}
        unf = R["strata"]["cli:unflagged"][f"rate_{mode}"]
        pfp = R["strata"]["pf_only:cli"][f"rate_{mode}"]
        fl = pools["cli"]["flagged"]
        R[f"cli_recall_main_{mode}"] = recall(fl, prec, [(pools["cli"]["unflagged"], unf), (pools["cli"]["pf_only"], pfp)])
        R[f"cli_recall_per_file_{mode}"] = recall({**fl, "pf": pools["cli"]["pf_only"]}, {**prec, "pf": pfp},
                                                  [(pools["cli"]["unflagged"], unf)])
        n_fl = sum(fl.values())
        R[f"cli_flagged_precision_weighted_{mode}"] = round(sum(fl[t] * prec[t] for t in fl) / n_fl, 3)
    # first audit: which reviewed misses does the per-file variant catch?
    d1 = os.path.join(ROOT, "labelling")
    K1 = json.load(open(os.path.join(d1, "key.json")))["key"]
    lab1 = load_labels(d1, ["labels.jsonl", "labels_reviewed.jsonl"])
    rows = []
    for i, k in sorted(K1.items()):
        if k["stratum"] != "unflagged":
            continue
        steps = load_run(raw_swe, raw_reb, k["bench"], k["run"])
        rows.append(dict(id=i, bench=k["bench"], label=lab1[i], pf=bool(steps[k["step"]]["w_redundant_view_pf"])))
    first = {}
    for b in ["swebench", "rebench", "all"]:
        rr = [r for r in rows if b == "all" or r["bench"] == b]
        yes = [r for r in rr if r["label"] == "yes"]
        no = [r for r in rr if r["label"] == "no"]
        first[b] = dict(unflagged=len(rr), labelled_waste=len(yes), caught_by_pf=sum(r["pf"] for r in yes),
                        pf_flags_on_labelled_no=sum(r["pf"] for r in no),
                        pf_flags_on_unsure=sum(r["pf"] for r in rr if r["label"] == "unsure"),
                        caught_ids=[r["id"] for r in yes if r["pf"]])
    R["first_audit_unflagged_vs_per_file"] = first
    R["pool_sizes"] = pools
    json.dump(R, open(os.path.join(d, "scores.json"), "w"), indent=1)
    print(json.dumps(R, indent=1))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
