"""arXiv search used for the related-work check (docs/related_work.md).

Usage (from an empty working directory): python scripts/lit_search.py results/lit/queries.txt
Appends results to ./seen.json ({arxiv_id: [published, title, abstract, query]}).
results/lit/candidates.csv was written from that file; arXiv relevance ranking can change over time.
"""
import urllib.request, urllib.parse, re, time, json, sys
qs=[l.strip() for l in open(sys.argv[1]) if l.strip()]
seen=json.load(open('seen.json')) if __import__('os').path.exists('seen.json') else {}
def get(u):
    for k in range(6):
        try:
            r=urllib.request.Request(u,headers={'User-Agent':'lit-check/0.1'})
            return urllib.request.urlopen(r,timeout=60).read().decode()
        except urllib.error.HTTPError as e:
            if e.code!=429: raise
            time.sleep(10*(k+1))
    raise SystemExit('rate limited')
for q in qs:
    u='https://export.arxiv.org/api/query?'+urllib.parse.urlencode({'search_query':q,'max_results':25,'sortBy':'relevance'})
    s=get(u); n=0
    for e in s.split('<entry>')[1:]:
        i=re.search(r'<id>http://arxiv.org/abs/(.*?)v\d+</id>',e).group(1)
        t=' '.join(re.search(r'<title>(.*?)</title>',e,re.S).group(1).split())
        d=re.search(r'<published>(.{10})',e).group(1)
        a=' '.join(re.search(r'<summary>(.*?)</summary>',e,re.S).group(1).split())
        if i not in seen: seen[i]=[d,t,a,q]; n+=1
    print(n,q,flush=True); json.dump(seen,open('seen.json','w'))
    time.sleep(4)
