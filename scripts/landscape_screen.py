"""Landscape analysis, step 2: rule-based prefilter of the candidate pool (title + abstract).

Pool = results/landscape/seen.json (fixed query list) + results/lit/candidates.csv (related-work search).
A paper passes the prefilter if its title/abstract
  (a) is about LLM agents (agent / agentic / tool-use / SWE-bench / web navigation / multi-step), and
  (b) names a run-level decision or prediction (predict, detect, monitor, early stop/termination,
      abort, restart, stuck, anomaly), and
  (c) names an outcome (fail/failure, success, doomed, error, stuck), and
  (d) mentions LLMs / language models / GPT / SWE- benchmarks / foundation models / coding agents or a
      named model family (Qwen, Claude, Llama, Gemini, DeepSeek). The model-family terms were added
      after the recall check missed 2610.35971.
The prefiltered list is then screened by hand against the inclusion criteria in
docs/landscape_protocol.md; decisions are recorded in results/landscape/screening.csv.

Usage: uv run python scripts/landscape_screen.py results/landscape
"""
import csv
import json
import os
import re
import sys

A = re.compile(r"\bagent|agentic|tool[- ]use|tool calls|swe-bench|web navigation|multi-step|multi-turn", re.I)
B = re.compile(r"predict|detect|monitor|early[- ]stop|early termination|abort|restart|stuck|anomal", re.I)
L = re.compile(r"\bLLM|language model|GPT|SWE-|foundation model|coding agent|Qwen|Claude|Llama|Gemini|DeepSeek", re.I)
C = re.compile(r"fail|success|doomed|error|stuck", re.I)


def main(d):
    pool = {k: dict(published=v[0], title=v[1], abstract=v[2], source="related_work" if v[3] == "related_work_search" else "landscape") for k, v in json.load(open(os.path.join(d, "seen.json"))).items()}
    with open("results/lit/candidates.csv") as f:
        for row in csv.DictReader(f):
            k = row.get("arxiv_id") or row.get("id")
            if k and k not in pool:
                pool[k] = dict(published=row.get("published", ""), title=row.get("title", ""), abstract=row.get("abstract", ""), source="related_work")
    keep = {k: v for k, v in pool.items() if A.search(v["title"] + " " + v["abstract"]) and B.search(v["title"] + " " + v["abstract"])
            and C.search(v["title"] + " " + v["abstract"]) and L.search(v["title"] + " " + v["abstract"])}
    with open(os.path.join(d, "prefiltered.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["arxiv_id", "published", "source", "title", "abstract"])
        for k, v in sorted(keep.items()):
            w.writerow([k, v["published"], v["source"], v["title"], v["abstract"]])
    print("pool", len(pool), "prefiltered", len(keep))


if __name__ == "__main__":
    main(sys.argv[1])
