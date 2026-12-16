"""Score the full-context, higher-effort re-label of both audit samples.

Inputs: results/labelling_recheck/labels.jsonl (413 labels, written blind to detector flags,
strata and the earlier labels, from packets built by scripts/build_label_recheck.py), the two
keys, and the earlier labels (first audit: the reviewed pass; CLI audit: its only pass).

Outputs results/labelling_recheck/scores.json and disagreements.md:
- detector precision per waste type (strict: unsure counts as not waste; lenient: as waste);
- the waste rate among unflagged steps and pool-weighted recall, as in the earlier scorers;
- agreement with the earlier labels (raw agreement and Cohen's kappa, 3-class and yes/not-yes).

Usage: uv run python scripts/score_label_recheck.py
"""
import json
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(__file__))
from score_labels import rate  # noqa: E402

R = os.path.join(os.path.dirname(__file__), "..", "results")
TYPES = ["format_error", "exact_repeat", "repeated_error", "redundant_view", "timeout", "output_overflow"]


def jl(p):
    return {j["id"]: j for j in map(json.loads, open(p))}


def kappa(a, b, cats):
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[c] * cb[c] for c in cats) / n ** 2
    return round((po - pe) / (1 - pe), 3) if pe < 1 else None, round(po, 3)


def recall(flag_pool, prec, miss):
    tp = sum(flag_pool[t] * prec[t] for t in flag_pool)
    fn = sum(n * r for n, r in miss)
    return round(tp / (tp + fn), 3) if tp + fn else None


def main():
    new = jl(os.path.join(R, "labelling_recheck", "labels.jsonl"))
    K1 = json.load(open(os.path.join(R, "labelling", "key.json")))
    K2 = json.load(open(os.path.join(R, "labelling_cli", "key.json")))
    old = {**jl(os.path.join(R, "labelling", "labels_reviewed.jsonl")), **jl(os.path.join(R, "labelling_cli", "labels.jsonl"))}
    key = {**K1["key"], **K2["key"]}
    assert set(new) == set(key), f"missing {sorted(set(key) - set(new))[:10]} extra {sorted(set(new) - set(key))[:10]}"
    bad = {i: new[i]["wasted"] for i in new if new[i]["wasted"] not in ("yes", "no", "unsure")}
    assert not bad, bad

    # strata: (bench, type) where type is a waste type, "unflagged" or "pf_only"
    def stratum(k):
        s = k["stratum"]
        if s.startswith("pf_only:"):
            return "pf_only"
        return s.split(":", 1)[1] if ":" in s else s

    by = defaultdict(list)
    for i, k in key.items():
        by[(k["bench"], stratum(k))].append(new[i]["wasted"])
    out = {"labeller": "Claude subagents at higher reasoning effort, full run context, blind to flags, strata and earlier labels; not a human",
           "n": len(new), "label_counts": dict(Counter(j["wasted"] for j in new.values()))}
    benches = ["swebench", "rebench", "cli"]
    out["precision"] = {t: {**{b: rate(by[(b, t)]) for b in benches if by[(b, t)]},
                            "all": rate(sum((by[(b, t)] for b in benches), []))} for t in TYPES}
    out["unflagged_waste_rate"] = {b: rate(by[(b, "unflagged")]) for b in benches}
    out["pf_only"] = {**{b: rate(by[(b, "pf_only")]) for b in benches}, "all": rate(sum((by[(b, "pf_only")] for b in benches), []))}

    # pool-weighted recall (main six-detector rule), per benchmark
    out["recall_est"] = {}
    for mode in ["rate_strict", "rate_lenient"]:
        for b in ["swebench", "rebench"]:
            pools = K1["pool_sizes"][b]
            prec = {t: rate(by[(b, t)])[mode] for t in TYPES}
            out["recall_est"].setdefault(b, {})[mode] = recall(pools["flagged"], prec, [(pools["unflagged"], out["unflagged_waste_rate"][b][mode])])
        pools = K2["pool_sizes"]["cli"]
        prec = {t: rate(by[("cli", t)])[mode] for t in TYPES}
        out["recall_est"].setdefault("cli", {})[mode] = recall(
            pools["flagged"], prec, [(pools["unflagged"], out["unflagged_waste_rate"]["cli"][mode]), (pools["pf_only"], out["pf_only"]["cli"][mode])])
    out["flagged_precision_weighted_strict"] = {}
    for b, pools in [("swebench", K1["pool_sizes"]["swebench"]), ("rebench", K1["pool_sizes"]["rebench"]), ("cli", K2["pool_sizes"]["cli"])]:
        fl = pools["flagged"]
        out["flagged_precision_weighted_strict"][b] = round(sum(fl[t] * rate(by[(b, t)])["rate_strict"] for t in TYPES) / sum(fl.values()), 3)

    # agreement with the earlier labels
    ids = sorted(key)
    a = [old[i]["wasted"] for i in ids]
    b = [new[i]["wasted"] for i in ids]
    k3, p3 = kappa(a, b, ["yes", "no", "unsure"])
    a2 = ["yes" if x == "yes" else "not" for x in a]
    b2 = ["yes" if x == "yes" else "not" for x in b]
    k2, p2 = kappa(a2, b2, ["yes", "not"])
    conf = Counter(zip(a, b))
    out["agreement_with_earlier"] = dict(
        kappa_3class=k3, agreement_3class=p3, kappa_yes_vs_not=k2, agreement_yes_vs_not=p2,
        confusion_earlier_by_new={f"{x}->{y}": c for (x, y), c in sorted(conf.items())},
        by_audit={aud: dict(zip(["kappa_yes_vs_not", "agreement_yes_vs_not"],
                                kappa([a2[j] for j, i in enumerate(ids) if i[0] == pre], [b2[j] for j, i in enumerate(ids) if i[0] == pre], ["yes", "not"])))
                  for aud, pre in [("first_audit", "L"), ("cli_audit", "C")]})
    # earlier precision on the same strata, for a side-by-side
    by_old = defaultdict(list)
    for i, k in key.items():
        by_old[(k["bench"], stratum(k))].append(old[i]["wasted"])
    out["earlier_precision_all"] = {t: rate(sum((by_old[(bb, t)] for bb in benches), [])) for t in TYPES}
    out["earlier_unflagged_waste_rate"] = {bb: rate(by_old[(bb, "unflagged")]) for bb in benches}

    d = os.path.join(R, "labelling_recheck")
    json.dump(out, open(os.path.join(d, "scores.json"), "w"), indent=1)
    lines = ["# Re-label vs earlier labels: disagreements\n",
             "Each line: id [bench] stratum | earlier -> new | earlier reason || new reason\n"]
    for i in ids:
        if old[i]["wasted"] != new[i]["wasted"]:
            lines.append(f"- {i} [{key[i]['bench']}] {key[i]['stratum']} | {old[i]['wasted']} -> {new[i]['wasted']} | "
                         f"{old[i].get('reason', '')} || {new[i]['reason']}")
    open(os.path.join(d, "disagreements.md"), "w").write("\n".join(lines) + "\n")

    print("labels", out["label_counts"])
    print(f"{'type':16s} {'new strict':>12s} {'CI':>16s} {'earlier strict':>15s}")
    for t in TYPES:
        p, q = out["precision"][t]["all"], out["earlier_precision_all"][t]
        print(f"{t:16s} {p['yes']:>4d}/{p['n']:<4d} {p['rate_strict']:.2f}  {str(p['ci_strict']):>16s}   {q['yes']:>3d}/{q['n']:<3d} {q['rate_strict']:.2f}")
    print("unflagged waste rate new:", {k: (v["yes"], v["n"]) for k, v in out["unflagged_waste_rate"].items()},
          "earlier:", {k: (v["yes"], v["n"]) for k, v in out["earlier_unflagged_waste_rate"].items()})
    print("pf_only:", {k: (v["yes"], v["n"]) for k, v in out["pf_only"].items()})
    print("recall:", out["recall_est"])
    print("weighted flagged precision:", out["flagged_precision_weighted_strict"])
    print("agreement:", json.dumps(out["agreement_with_earlier"]))


if __name__ == "__main__":
    main()
