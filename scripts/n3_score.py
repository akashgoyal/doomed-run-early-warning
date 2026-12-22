"""N3: score StopLoss windows with llama-server (docs/n3_stoploss_plan.md).

StopLoss's failure score is the softmax over the next-token logits of the first tokens of CONTINUE,
DELIVER and ABORT, read at ABORT (stoploss/score.py). llama-server returns, with n_probs > 0 and
post_sampling_probs off, the top tokens' probabilities from the softmax of the raw logits over the
whole vocabulary; the ratio p(ABORT) / (p(CONTINUE) + p(DELIVER) + p(ABORT)) is exactly that score.
A readout token missing from the returned top list is bounded by the smallest listed probability
and counted (`n_missing`).

Every request sets the LoRA scale explicitly (llama-server applies scale 0 to adapters a request
does not list). One forward pass per window (n_predict 1), no prompt cache, temperature 0.

Resumable: windows already in --out are skipped. Writes one JSON line per window:
{id, p_abort, p3 (probability mass of the three tokens), n_missing, tokens_evaluated, server}.

Usage: python scripts/n3_score.py --windows runs/n3/windows.jsonl.gz --meta runs/n3/windows.meta.json \
         --servers http://localhost:8100,...,http://localhost:8107 --out runs/n3/scores.jsonl [--per-server 2]
"""
import argparse
import concurrent.futures as cf
import gzip
import itertools
import json
import math
import sys
import threading
import time
import urllib.request

N_PROBS = 50


def post(url, body, timeout):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def score_one(server, w, readout, lora_scale, timeout, tries=4):
    body = {"prompt": w["text"], "n_predict": 1, "n_probs": N_PROBS, "temperature": 0.0, "cache_prompt": False,
            "post_sampling_probs": False, "lora": [{"id": 0, "scale": lora_scale}]}
    for attempt in range(tries):
        try:
            r = post(server.rstrip("/") + "/completion", body, timeout)
            break
        except Exception:  # noqa: BLE001
            if attempt == tries - 1:
                raise
            time.sleep(5 * 2 ** attempt)
    top = r["completion_probabilities"][0]["top_logprobs"]
    lp = {t["id"]: t["logprob"] for t in top}
    floor = min(lp.values())
    vals = [lp.get(readout[k], floor) for k in ("CONTINUE", "DELIVER", "ABORT")]
    m = max(vals)
    e = [math.exp(v - m) for v in vals]
    return dict(id=w["id"], p_abort=e[2] / sum(e), p3=sum(math.exp(v) for v in vals),
                n_missing=sum(readout[k] not in lp for k in ("CONTINUE", "DELIVER", "ABORT")),
                tokens_evaluated=r.get("tokens_evaluated"), n_tokens=w.get("n_tokens"), server=server)


def read_windows(path, ids=None, limit=0):
    op = gzip.open if path.endswith(".gz") else open
    n = 0
    with op(path, "rt") as f:
        for line in f:
            w = json.loads(line)
            if ids is None or w["id"] in ids:
                yield w
                n += 1
                if limit and n >= limit:
                    return


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--windows", required=True)
    ap.add_argument("--meta", required=True, help="windows.meta.json (readout token ids)")
    ap.add_argument("--servers", required=True, help="comma-separated llama-server base URLs")
    ap.add_argument("--out", required=True)
    ap.add_argument("--per-server", type=int, default=2, help="requests in flight per server (= its parallel slots)")
    ap.add_argument("--lora-scale", type=float, default=1.0)
    ap.add_argument("--limit", type=int, default=0, help="score only the first N windows (validation)")
    ap.add_argument("--ids", default="", help="file with window ids to score (one per line)")
    ap.add_argument("--timeout", type=float, default=600)
    a = ap.parse_args(argv)
    readout = json.load(open(a.meta))["readout_token_ids"]
    servers = [s.strip() for s in a.servers.split(",") if s.strip()]
    done = set()
    try:
        with open(a.out) as f:
            for line in f:
                try:
                    done.add(json.loads(line)["id"])
                except Exception:  # noqa: BLE001  a line cut by a kill: that window is scored again
                    pass
    except FileNotFoundError:
        pass
    ids = set(open(a.ids).read().split()) if a.ids else None
    todo = [w for w in read_windows(a.windows, ids, a.limit) if w["id"] not in done]
    print(f"{len(done)} already scored, {len(todo)} to score on {len(servers)} server(s)", flush=True)
    lock = threading.Lock()
    cycle = itertools.cycle(servers)
    t0, n, mism, miss = time.time(), 0, 0, 0
    with open(a.out, "a") as out, cf.ThreadPoolExecutor(len(servers) * a.per_server) as ex:
        futs = {ex.submit(score_one, next(cycle), w, readout, a.lora_scale, a.timeout): w["id"] for w in todo}
        for f in cf.as_completed(futs):
            try:
                row = f.result()
            except Exception as e:  # noqa: BLE001
                print(f"FAILED {futs[f]}: {e}", flush=True)
                continue
            with lock:
                out.write(json.dumps(row) + "\n")
                out.flush()
                n += 1
                mism += row["tokens_evaluated"] is not None and row["n_tokens"] is not None and row["tokens_evaluated"] != row["n_tokens"]
                miss += row["n_missing"] > 0
                if n % 500 == 0 or n == len(todo):
                    rate = n / (time.time() - t0)
                    print(f"{n}/{len(todo)} scored, {rate:.1f}/s, ETA {(len(todo) - n) / rate / 3600:.1f} h; "
                          f"token-count mismatches {mism}, windows with a readout token outside the top {N_PROBS}: {miss}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
