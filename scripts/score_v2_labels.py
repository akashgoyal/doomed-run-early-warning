"""Score v1 and v2 detectors on the fresh held-out label sample (results/labelling_v2).

The sample is stratified by v2 flag within each benchmark (scripts/sample_v2_labelling.py). The
strata (each v2 type, v1-only, neither) partition all steps. So each item gets the weight
pool size / items sampled from its stratum, and precision and recall of *any* detector set (v1 or
v2, all types or one) are inverse-probability-weighted estimates over the same items. Unsure
labels count as not waste (strict). 95% intervals: 2000 bootstrap draws within strata (seed 0).

Usage: uv run python scripts/score_v2_labels.py
"""
import json
import os
from collections import defaultdict

import numpy as np

R = os.path.join(os.path.dirname(__file__), "..", "results", "labelling_v2")
V1 = ["format_error", "exact_repeat", "repeated_error", "redundant_view", "timeout", "output_overflow"]
V2 = ["format_error", "exact_repeat", "rerun_unchanged", "repeated_error", "redundant_view", "timeout"]
BENCHES = ["swebench", "rebench", "cli"]


def main():
    K = json.load(open(os.path.join(R, "key.json")))
    key, pools = K["key"], K["pool_sizes"]
    lab = {j["id"]: j for j in map(json.loads, open(os.path.join(R, "labels.jsonl")))}
    assert set(lab) == set(key), "labels and key differ"
    items = []
    count = defaultdict(int)
    for i, k in key.items():
        count[(k["bench"], k["stratum"])] += 1
    for i, k in key.items():
        b, st = k["bench"], k["stratum"]
        p = pools[b]
        size = p["none"] if st == "v2:none" else p["v1_only"] if st == "v1_only" else p["flagged"][st[3:]]
        items.append(dict(id=i, bench=b, stratum=st, w=size / count[(b, st)], y=int(lab[i]["wasted"] == "yes"),
                          v1=k["v1"], v2=k["v2"]))

    def flag(it, ver, types):
        return any(it[ver][t] for t in types)

    def est(sub, ver, types):
        w = np.array([x["w"] for x in sub])
        y = np.array([x["y"] for x in sub])
        f = np.array([flag(x, ver, types) for x in sub], dtype=float)
        tp = (w * y * f).sum()
        return dict(precision=tp / (w * f).sum() if (w * f).sum() else None, recall=tp / (w * y).sum() if (w * y).sum() else None,
                    flagged_items=int(f.sum()))

    rng = np.random.default_rng(0)
    strata = defaultdict(list)
    for x in items:
        strata[(x["bench"], x["stratum"])].append(x)

    def boot(fn, n=2000):
        vals = []
        for _ in range(n):
            s = []
            for lst in strata.values():
                s += [lst[j] for j in rng.integers(0, len(lst), len(lst))]
            vals.append(fn(s))
        return vals

    out = {"labeller": "Claude subagents at higher reasoning effort, full run context, blind to flags and strata; not a human",
           "n": len(items), "yes": sum(x["y"] for x in items)}
    # v2_final drops rerun_unchanged, which failed on this held-out sample (7/24). That choice was
    # made after seeing these labels, so v2_final's numbers here are optimistic; v2_all is the
    # pre-specified v2.
    V2F = [t for t in V2 if t != "rerun_unchanged"]
    sets = {"v1_all": ("v1", V1), "v2_all": ("v2", V2), "v2_final": ("v2", V2F), "v1_format_exact": ("v1", ["format_error", "exact_repeat"])}
    sets.update({f"v1:{t}": ("v1", [t]) for t in V1})
    sets.update({f"v2:{t}": ("v2", [t]) for t in V2})
    for scope in BENCHES + ["all"]:
        sub = [x for x in items if scope == "all" or x["bench"] == scope]
        res = {}
        for name, (ver, types) in sets.items():
            res[name] = est(sub, ver, types)
        for name in ["v1_all", "v2_all", "v2_final"]:
            ver, types = sets[name]
            bs = boot(lambda s: est([x for x in s if scope == "all" or x["bench"] == scope], ver, types))
            for m in ["precision", "recall"]:
                v = [b[m] for b in bs if b[m] is not None]
                res[name][f"{m}_ci95"] = [float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))]
        out[scope] = res
    # raw counts per stratum, for reading
    out["strata"] = {f"{b}|{st}": dict(n=len(v), yes=sum(x["y"] for x in v)) for (b, st), v in sorted(strata.items())}
    json.dump(out, open(os.path.join(R, "scores.json"), "w"), indent=1, default=float)
    lines = ["# v2 held-out sample: items where label and v2 flag disagree\n"]
    for x in sorted(items, key=lambda x: x["id"]):
        f2 = any(x["v2"].values())
        if f2 != bool(x["y"]):
            lines.append(f"- {x['id']} [{x['bench']}] {x['stratum']} label={lab[x['id']]['wasted']}: {lab[x['id']]['reason']}")
    open(os.path.join(R, "disagreements.md"), "w").write("\n".join(lines) + "\n")

    def f(v):
        return "  -  " if v is None else f"{v:.2f}"
    print(f"{'set':22s} " + " ".join(f"{b:>18s}" for b in BENCHES + ["all"]))
    for name in sets:
        print(f"{name:22s} " + " ".join(f"P {f(out[b][name]['precision'])} R {f(out[b][name]['recall'])}" for b in BENCHES + ["all"]))
    for b in BENCHES + ["all"]:
        for name in ["v1_all", "v2_all", "v2_final"]:
            r = out[b][name]
            print(b, name, "P", f(r["precision"]), [round(v, 2) for v in r["precision_ci95"]], "R", f(r["recall"]), [round(v, 2) for v in r["recall_ci95"]])
    print(json.dumps(out["strata"]))


if __name__ == "__main__":
    main()
