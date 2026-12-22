"""N3: build StopLoss monitor windows from our SWE-rebench runs (docs/n3_stoploss_plan.md).

Uses StopLoss's own window code (github.com/TIGER-AI-Lab/StopLoss, commit pinned below) so the prompt,
the truncation (700 / 900 characters, 1,600-token budget, middle omission) and the chat template are
exactly theirs. Only the trajectory reader is ours: SWE-rebench leaderboard trajectories (schema
1.1.0, common scaffold swelike-py) instead of Harbor ATIF. One (action, observation) pair per tool
call: the action is the assistant text since the previous call plus the command; the observation is
the tool's output (or its error).

Output: one gzipped JSON line per window with the fully templated text the monitor reads, its token
count, and the run's labels, so the pod needs no tokenizer and no other data.

Usage (needs transformers for the tokenizer only, no torch):
  uv run --with transformers python scripts/n3_build_windows.py --stoploss <StopLoss clone> \
      --tokenizer <dir with Qwen2.5-7B-Instruct tokenizer files> --train-tasks <tasks in StopLoss train.jsonl> \
      --out runs/n3/windows.jsonl.gz
"""
import argparse
import glob
import gzip
import hashlib
import json
import os
import sys
from multiprocessing import Pool

import pandas as pd

ROOT = os.path.join(os.path.dirname(__file__), "..")
KS = (5, 11, 20, 32, 50)  # fixed checks, all on StopLoss's grid 5, 8, 11, ... (pre-specified)
STOPLOSS_COMMIT = "c131d69"
QWEN_REVISION = "a09a35458c702b33eeacc393d103063234e8bc28"
ADAPTER_REVISION = "acceabf1d1ab6fc95b4d3058eeb6e9ac8d03b446"


def pairs_from_rebench(traj: dict, action_chars: int, obs_chars: int) -> list[tuple[str, str]]:
    sys.path.insert(0, os.path.join(ROOT, "src"))
    from drw.rebench import _err, _parse_input
    events = traj["events"]
    results = {e["tool_call_id"]: e for e in events if e["type"] == "tool_result" and e.get("tool_call_id")}
    pairs, text = [], []
    for e in events:
        t = e["type"]
        if t in ("assistant_message", "assistant_analysis"):
            if e.get("content"):
                text.append(str(e["content"]))
            continue
        if t != "tool_call":
            continue
        tool = e.get("tool") or ""
        args = _parse_input(e.get("input"))
        cmd = args.get("command") if tool == "bash_terminal" else None
        cmd = cmd or (f"{tool} {json.dumps(args, ensure_ascii=False)}" if tool else str(e.get("input")))
        r = results.get(e.get("tool_call_id"), {})
        content = r.get("content")
        er = _err(r)
        obs = str(content) if content is not None else (json.dumps(er) if er else "")
        action = ("\n".join(text) + "\n" + str(cmd)).strip()
        pairs.append((action[:action_chars], obs[:obs_chars]))
        text = []
    return pairs


_TOK = None


def init(tok_dir, stoploss):
    global _TOK
    sys.path.insert(0, stoploss)
    from transformers import AutoTokenizer
    _TOK = AutoTokenizer.from_pretrained(tok_dir)


def windows_of(row):
    from stoploss import sequence, windows
    pairs = pairs_from_rebench(json.loads(row["trajectory"]), windows.ACTION_CHARS, windows.OBSERVATION_CHARS)
    out = []
    for k in KS:
        if k > len(pairs):
            continue
        prompt, omitted = windows.fit_to_budget(pairs, k, _TOK, 1600)
        text = sequence.render(_TOK, prompt)
        out.append(dict(id=f"{row['trajectory_id']}|{k}", trajectory_id=row["trajectory_id"], k=k, n_pairs=len(pairs),
                        text=text, n_tokens=len(sequence.prompt_ids(_TOK, prompt)), middle_omitted=omitted,
                        prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest()[:16]))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stoploss", required=True)
    ap.add_argument("--tokenizer", required=True)
    ap.add_argument("--train-tasks", required=True, help="one SWE-rebench task id per line (tasks in StopLoss train.jsonl)")
    ap.add_argument("--raw", default=os.path.join(ROOT, "data", "raw_rebench"))
    ap.add_argument("--runs", default=os.path.join(ROOT, "data", "rebench_runs.parquet"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--limit", type=int, default=0, help="first N runs only (testing)")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    runs = pd.read_parquet(args.runs)
    keep = set(runs.trajectory_id)
    train = set(open(args.train_tasks).read().split())
    train_repos = {t.rsplit("-", 1)[0] for t in train}
    meta = runs.set_index("trajectory_id")
    def runs_by_file():  # one parquet file at a time: all trajectories do not fit in memory
        left = args.limit or None
        for f in sorted(glob.glob(os.path.join(args.raw, "py-*.parquet"))):
            df = pd.read_parquet(f, columns=["trajectory_id", "repo", "scaffold", "trajectory"])
            recs = df[(df.scaffold == "swelike-py") & df.trajectory_id.isin(keep)].to_dict("records")
            del df
            if left is not None:
                recs = recs[:left]
                left -= len(recs)
            yield recs
            if left is not None and left <= 0:
                return

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    n = n_runs = 0
    with Pool(args.workers, initializer=init, initargs=(args.tokenizer, args.stoploss)) as pool, gzip.open(args.out, "wt") as out:
        for recs in runs_by_file():
            for row, ws in zip(recs, pool.imap(windows_of, recs, chunksize=4)):
                n_runs += 1
                m = meta.loc[row["trajectory_id"]]
                base = row["repo"].replace("/", "__")
                for w in ws:
                    w.update(agent_config_id=m.agent_config_id, instance_id=m.instance_id, resolved=int(m.resolved),
                             repo=row["repo"], repo_in_stoploss_train=base in train_repos,
                             task_in_stoploss_train=m.instance_id.replace("_interface", "") in train)
                    out.write(json.dumps(w, ensure_ascii=False) + "\n")
                    n += 1
            print(f"{n_runs} runs, {n} windows", flush=True)
    from transformers import AutoTokenizer
    sys.path.insert(0, args.stoploss)
    from stoploss import sequence
    tok = AutoTokenizer.from_pretrained(args.tokenizer)
    h = hashlib.sha256()
    with gzip.open(args.out, "rt") as f:
        for line in f:
            w = json.loads(line)
            h.update(f"{w['id']} {w['prompt_sha256']} {w['n_tokens']}\n".encode())
    info = dict(windows=n, runs=n_runs, digest=h.hexdigest(), ks=KS, readout_token_ids=dict(zip(sequence.LABELS, sequence.first_token_ids(tok))),
                stoploss_commit=STOPLOSS_COMMIT, base_model="Qwen/Qwen2.5-7B-Instruct@" + QWEN_REVISION,
                adapter="TIGER-Lab/StopLoss-Qwen2.5-7B-Instruct@" + ADAPTER_REVISION, max_len=1600)
    open(args.out.replace(".jsonl.gz", ".meta.json"), "w").write(json.dumps(info, indent=1))
    print(json.dumps(info, indent=1))


if __name__ == "__main__":
    main()
