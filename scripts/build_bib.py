"""Build docs/paper/latex/references.bib from the arXiv export API for every arXiv ID cited in
docs/paper/draft.md, plus the dataset papers. Usage: uv run python scripts/build_bib.py"""
import re
import time
import urllib.request
import xml.etree.ElementTree as ET

EXTRA = {"2310.06770": "swebench", "2505.20411": "swerebench", "2407.16741": "openhands"}
NS = {"a": "http://www.w3.org/2005/Atom"}


def main():
    ids = sorted(set(re.findall(r"\b(\d{4}\.\d{5})\b", open("docs/paper/draft.md").read())) | set(EXTRA))
    url = "https://export.arxiv.org/api/query?max_results=100&id_list=" + ",".join(ids)
    req = urllib.request.Request(url, headers={"User-Agent": "bib-builder/0.1"})
    for wait in [0, 10, 30, 60, 120]:
        time.sleep(wait)
        try:
            root = ET.fromstring(urllib.request.urlopen(req, timeout=60).read())
            break
        except Exception as err:  # arXiv rate-limits bursts (HTTP 429)
            print("retry after", err)
    else:
        raise SystemExit("arXiv API unavailable")
    out = []
    for e in root.findall("a:entry", NS):
        aid = re.sub(r"v\d+$", "", e.find("a:id", NS).text.rsplit("/", 1)[-1])
        title = " ".join(e.find("a:title", NS).text.split())
        authors = [a.find("a:name", NS).text for a in e.findall("a:author", NS)]
        year = e.find("a:published", NS).text[:4]
        key = EXTRA.get(aid, "arxiv" + aid.replace(".", ""))
        auth = " and ".join(authors[:10]) + (" and others" if len(authors) > 10 else "")
        out.append(f"@article{{{key},\n  title={{{{{title}}}}},\n  author={{{auth}}},\n  journal={{arXiv preprint arXiv:{aid}}},\n  year={{{year}}}\n}}\n")
        print(aid, key, year, title[:70])
    out.append("@misc{tb2,\n  title={{Terminal-Bench 2.0 leaderboard}},\n  author={{Terminal-Bench team}},\n  howpublished={\\url{https://www.tbench.ai}},\n  year={2026}\n}\n")
    out.append("@misc{nebius,\n  title={{OpenHands trajectories corpus}},\n  author={{Nebius}},\n  howpublished={Hugging Face dataset},\n  year={2025}\n}\n")
    open("docs/paper/latex/references.bib", "w").write("\n".join(out))
    missing = set(ids) - {re.sub(r"v\d+$", "", e.find("a:id", NS).text.rsplit("/", 1)[-1]) for e in root.findall("a:entry", NS)}
    print("missing:", missing)


if __name__ == "__main__":
    main()
