"""Landscape analysis, step 1: candidate pool from a fixed arXiv query list.

Usage: uv run python scripts/landscape_search.py results/landscape/queries.txt results/landscape/seen.json
Writes {arxiv_id: [published, title, abstract, first query]}; 50 results per query, relevance order.
Earlier candidates from the related-work search (results/lit/candidates.csv) are merged in by the
screening script. arXiv relevance ranking can change over time, so the pool is saved as fetched.
"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request


def get(u):
    for k in range(6):
        try:
            r = urllib.request.Request(u, headers={"User-Agent": "lit-check/0.1"})
            return urllib.request.urlopen(r, timeout=60).read().decode()
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            time.sleep(10 * (k + 1))
    raise SystemExit("rate limited")


def main(qfile, out):
    qs = [line.strip() for line in open(qfile) if line.strip()]
    seen = json.load(open(out)) if os.path.exists(out) else {}
    for q in qs:
        u = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode({"search_query": q, "max_results": 50, "sortBy": "relevance"})
        s = get(u)
        n = 0
        for e in s.split("<entry>")[1:]:
            i = re.search(r"<id>http://arxiv.org/abs/(.*?)v\d+</id>", e).group(1)
            t = " ".join(re.search(r"<title>(.*?)</title>", e, re.S).group(1).split())
            d = re.search(r"<published>(.{10})", e).group(1)
            a = " ".join(re.search(r"<summary>(.*?)</summary>", e, re.S).group(1).split())
            if i not in seen:
                seen[i] = [d, t, a, q]
                n += 1
        print(n, q, flush=True)
        json.dump(seen, open(out, "w"), indent=0)
        time.sleep(4)


if __name__ == "__main__":
    main(*sys.argv[1:3])
