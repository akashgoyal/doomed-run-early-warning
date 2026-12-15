"""Score the detectors against the blind labels (results/labelling/labels.jsonl).

Labeller: Claude (the model running this project), working blind to the detector
flags and strata. This is not a human annotation. See docs/decisions.md.

Outputs results/labelling/scores.json and results/labelling/disagreements.md.
"""
import json
import math
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
D = ROOT / "results" / "labelling"
TYPES = ["format_error", "exact_repeat", "repeated_error", "redundant_view", "timeout", "output_overflow"]


def wilson(k, n, z=1.96):
    if n == 0:
        return [None, None]
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return [round(c - h, 3), round(c + h, 3)]


def rate(labels):
    n = len(labels)
    yes = sum(l == "yes" for l in labels)
    uns = sum(l == "unsure" for l in labels)
    return {
        "n": n, "yes": yes, "unsure": uns, "no": n - yes - uns,
        "rate_strict": round(yes / n, 3) if n else None,          # unsure -> no
        "rate_lenient": round((yes + uns) / n, 3) if n else None,  # unsure -> yes
        "ci_strict": wilson(yes, n),
    }


def main(labels_file="labels.jsonl", tag=""):
    key = json.load(open(D / "key.json"))
    pools, key = key["pool_sizes"], key["key"]
    labs = {j["id"]: j for j in map(json.loads, open(D / labels_file))}
    assert set(labs) == set(key), "labels and key ids differ"

    by = defaultdict(list)
    for i, k in key.items():
        st = k["stratum"].replace("flagged:", "")
        by[(k["bench"], st)].append(labs[i]["wasted"])
        by[("all", st)].append(labs[i]["wasted"])

    out = {"labeller": "Claude (model), blind to flags; not a human", "precision": {}, "unflagged_waste_rate": {}, "recall_est": {}}
    for t in TYPES:
        out["precision"][t] = {b: rate(by[(b, t)]) for b in ["swebench", "rebench", "all"]}
    for b in ["swebench", "rebench", "all"]:
        out["unflagged_waste_rate"][b] = rate(by[(b, "unflagged")])

    # Recall estimate per benchmark: weight each stratum's yes-rate by its pool size.
    for b in ["swebench", "rebench"]:
        res = {}
        for mode in ["rate_strict", "rate_lenient"]:
            caught = sum(pools[b]["flagged"][t] * out["precision"][t][b][mode] for t in TYPES)
            missed = pools[b]["unflagged"] * out["unflagged_waste_rate"][b][mode]
            res[mode] = {"caught_steps": round(caught), "missed_steps": round(missed),
                         "recall": round(caught / (caught + missed), 3)}
        out["recall_est"][b] = res
    # Overall flagged precision, pool-weighted
    for b in ["swebench", "rebench"]:
        tot = sum(pools[b]["flagged"].values())
        out.setdefault("flagged_precision_weighted", {})[b] = round(
            sum(pools[b]["flagged"][t] * out["precision"][t][b]["rate_strict"] for t in TYPES) / tot, 3)

    json.dump(out, open(D / f"scores{tag}.json", "w"), indent=1)

    # Disagreement list for review
    lines = ["# Label/detector disagreements\n",
             "Flagged steps labelled not-waste/unsure, and unflagged steps labelled waste.\n"]
    for i in sorted(key):
        k, l = key[i], labs[i]
        flagged = k["stratum"] != "unflagged"
        if (flagged and l["wasted"] != "yes") or (not flagged and l["wasted"] != "no"):
            lines.append(f"- {i} [{k['bench']}] {k['stratum']} label={l['wasted']}: {l['reason']}")
    (D / f"disagreements{tag}.md").write_text("\n".join(lines) + "\n")

    print(f"{'type':16s} {'swebench':>14s} {'rebench':>14s} {'all (strict / lenient)':>26s}")
    for t in TYPES:
        p = out["precision"][t]
        print(f"{t:16s} {p['swebench']['yes']:>3d}/{p['swebench']['n']:<3d}      {p['rebench']['yes']:>3d}/{p['rebench']['n']:<3d}      "
              f"{p['all']['rate_strict']:.2f} / {p['all']['rate_lenient']:.2f}  CI {p['all']['ci_strict']}")
    for b in ["swebench", "rebench", "all"]:
        u = out["unflagged_waste_rate"][b]
        print(f"unflagged {b}: yes {u['yes']}/{u['n']} unsure {u['unsure']}  strict {u['rate_strict']} CI {u['ci_strict']}")
    print("recall:", json.dumps(out["recall_est"]))
    print("weighted flagged precision:", out["flagged_precision_weighted"])


if __name__ == "__main__":
    print("== blind first pass ==")
    main()
    print("== after full-context review ==")
    main("labels_reviewed.jsonl", "_reviewed")
