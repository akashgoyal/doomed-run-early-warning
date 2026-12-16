"""Fetch arXiv abstracts for the related-work candidates (results/lit/candidates.csv has titles only)
and add them to the landscape pool file as source=related_work.

Usage: uv run python scripts/landscape_fetch_abstracts.py results/landscape/seen.json
"""
import csv
import json
import re
import sys
import time
import urllib.parse
import urllib.request


def main(out):
    seen = json.load(open(out))
    ids = [r["arxiv_id"] for r in csv.DictReader(open("results/lit/candidates.csv")) if r["arxiv_id"] not in seen]
    for i in range(0, len(ids), 100):
        u = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode({"id_list": ",".join(ids[i:i + 100]), "max_results": 100})
        s = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "lit-check/0.1"}), timeout=90).read().decode()
        for e in s.split("<entry>")[1:]:
            m = re.search(r"<id>http://arxiv.org/abs/(.*?)(v\d+)?</id>", e)
            k = m.group(1)
            t = " ".join(re.search(r"<title>(.*?)</title>", e, re.S).group(1).split())
            d = re.search(r"<published>(.{10})", e).group(1)
            a = " ".join(re.search(r"<summary>(.*?)</summary>", e, re.S).group(1).split())
            seen[k] = [d, t, a, "related_work_search"]
        print(i, len(seen), flush=True)
        time.sleep(4)
    json.dump(seen, open(out, "w"), indent=0)


if __name__ == "__main__":
    main(sys.argv[1])
