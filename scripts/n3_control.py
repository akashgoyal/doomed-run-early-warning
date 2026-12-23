"""N3 positive control: does our scoring pipeline reproduce StopLoss on its own data?

N3's pre-registered result was "no transfer" (pooled AUROC below 0.55 at every check). This
diagnostic separates a broken pipeline from domain shift. It scores a sample of StopLoss's own
training windows (TIGER-Lab/StopLoss-Training-Data, train.jsonl, CC-BY-4.0) with the same servers
and scorer as N3. These windows were seen in training, so a high AUROC shows that the pipeline
works, not that the monitor generalises. It does not change N3's analysis or verdict.

  build (needs the StopLoss code and the Qwen2.5 tokenizer; done once, file committed):
    python scripts/n3_control.py build --train train.jsonl --stoploss <StopLoss checkout> \
        --tokenizer <Qwen2.5 tokenizer dir> --out data/n3_control_windows.jsonl.gz
  evaluate (after scripts/n3_score.py scored the file on the pod):
    python scripts/n3_control.py eval data/n3_control_windows.jsonl.gz runs/n3/control_scores.jsonl results/n3_control
"""
from __future__ import annotations

import argparse
import gzip
import json
import random
import sys
from pathlib import Path

N_TASKS = 300  # tasks sampled at random (seed 0); all of their windows are kept


def build(a):
    sys.path.insert(0, a.stoploss)
    from stoploss import sequence  # noqa: PLC0415
    from transformers import AutoTokenizer  # noqa: PLC0415
    tok = AutoTokenizer.from_pretrained(a.tokenizer)
    rows = [json.loads(l) for l in open(a.train)]
    tasks = sorted({r["task"] for r in rows})
    keep = set(random.Random(0).sample(tasks, N_TASKS))
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with gzip.open(a.out, "wt") as f:
        for i, r in enumerate(rows):
            if r["task"] not in keep:
                continue
            text = sequence.render(tok, r["prompt"])
            f.write(json.dumps(dict(id=f"train{i}", task=r["task"], k=r["k"], label=r["label"], text=text,
                                    n_tokens=len(sequence.prompt_ids(tok, r["prompt"])))) + "\n")
            n += 1
    print(f"{n} windows from {len(keep)} tasks -> {a.out}")


def auc(pos, neg):
    from scipy.stats import mannwhitneyu  # noqa: PLC0415
    if not pos or not neg:
        return None
    return float(mannwhitneyu(pos, neg).statistic / (len(pos) * len(neg)))


def evaluate(a):
    import numpy as np  # noqa: PLC0415
    w = {}
    with gzip.open(a.windows, "rt") as f:
        for l in f:
            r = json.loads(l)
            w[r["id"]] = r
    s = {}
    for l in open(a.scores):
        if l.strip():
            r = json.loads(l)
            s[r["id"]] = r
    both = [(w[i], s[i]) for i in w if i in s]
    p = [x["p_abort"] for _, x in both]
    lab = [x["label"] for x, _ in both]
    pooled = auc([q for q, l in zip(p, lab) if l == "ABORT"], [q for q, l in zip(p, lab) if l != "ABORT"])
    res = dict(windows=len(w), scored=len(both), tasks=len({x["task"] for x, _ in both}), labels={k: lab.count(k) for k in set(lab)},
               auroc_abort=pooled,
               mean_p_abort={k: float(np.mean([q for q, l in zip(p, lab) if l == k])) for k in set(lab)},
               token_count_mismatch=sum(y.get("tokens_evaluated") not in (None, x["n_tokens"]) for x, y in both),
               note="StopLoss training windows (seen in training): checks the pipeline, not generalisation")
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "analysis.json").write_text(json.dumps(res, indent=1))
    md = ["# N3 positive control: StopLoss on a sample of its own training windows", "",
          "Diagnostic only (not pre-registered); N3's verdict is unchanged. Training windows, so this tests",
          "the scoring pipeline, not generalisation.", "", f"```\n{json.dumps(res, indent=1)}\n```", ""]
    (out / "summary.md").write_text("\n".join(md))
    print("\n".join(md))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    for k in ("--train", "--stoploss", "--tokenizer", "--out"):
        b.add_argument(k, required=True)
    e = sub.add_parser("eval")
    e.add_argument("windows")
    e.add_argument("scores")
    e.add_argument("out")
    a = ap.parse_args()
    build(a) if a.cmd == "build" else evaluate(a)


if __name__ == "__main__":
    main()
