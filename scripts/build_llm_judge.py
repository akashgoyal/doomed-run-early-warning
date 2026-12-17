"""Packets for the LLM-judge failure monitor (pre-specified in docs/decisions.md, 2026-12-17, N2).

SWE-rebench runs still alive at step 20. 150 (agent, task) groups with both outcomes contribute
one failed and one solved run each; 150 more runs are drawn uniformly from all alive runs. Each
packet shows the task statement and the first 20 steps (command, exit code, clipped output),
without agent name, outcome or metadata. Pair members go to different chunks.

Usage: uv run python scripts/build_llm_judge.py data results/llm_judge
"""
import glob
import json
import os
import random
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from drw.rebench import steps_from_rebench  # noqa: E402

SEED = 41
K = 20
N_PAIRS = 150
N_UNIFORM = 150
N_CHUNKS = 25
TASK_CLIP, OBS_CLIP, CMD_CLIP = 2500, 500, 600


def clip(s, n):
    s = "" if s is None else str(s)
    return s if len(s) <= n else s[: n // 2] + f" [... {len(s) - n} chars cut ...] " + s[-n // 2:]


def task_text(tr):
    # user prompts carry the issue; the system prompt is scaffold boilerplate shared by all runs
    p = [x for x in (tr.get("prompts") or []) if isinstance(x, dict) and x.get("role") == "user"]
    txt = "\n\n".join(str(x.get("content", "")) for x in p)
    return txt if len(txt) <= TASK_CLIP else txt[:TASK_CLIP] + f" [... {len(txt) - TASK_CLIP} chars cut ...]"


def render(i, tr):
    st = steps_from_rebench(tr)[:K]
    out = [f"=== RUN {i} ===", "TASK:", task_text(tr), "", f"FIRST {K} STEPS:"]
    for j, s in enumerate(st):
        rc = s.get("returncode")
        rc = "n/a" if rc is None else rc
        cmd = s.get("cmd")
        cmd = "<no executable action>" if cmd in (None, "", "None") else clip(cmd, CMD_CLIP)
        out.append(f"--- step {j} | exit {rc}")
        out.append(f"$ {cmd}")
        out.append(clip(s.get("obs") or "", OBS_CLIP))
    out.append("")
    return "\n".join(out)


def main(data, out):
    rng = random.Random(SEED)
    runs = pd.read_parquet(os.path.join(data, "rebench_runs.parquet"),
                           columns=["trajectory_id", "instance_id", "agent_config_id", "resolved", "n_steps"])
    runs = runs[runs.resolved.notna() & (runs.n_steps > K)].copy()
    runs["failed"] = (~runs.resolved.astype(bool)).astype(int)
    g = runs.groupby(["agent_config_id", "instance_id"]).failed.agg(["min", "max"])
    mixed = sorted(g[(g["min"] == 0) & (g["max"] == 1)].index.tolist())
    pick = rng.sample(mixed, N_PAIRS)
    items = []
    for gi, (c, t) in enumerate(pick):
        r = runs[(runs.agent_config_id == c) & (runs.instance_id == t)]
        f = rng.choice(sorted(r[r.failed == 1].trajectory_id))
        s = rng.choice(sorted(r[r.failed == 0].trajectory_id))
        items += [dict(trajectory_id=f, role="pair", pair=gi, failed=1), dict(trajectory_id=s, role="pair", pair=gi, failed=0)]
    used = {x["trajectory_id"] for x in items}
    pool = sorted(set(runs.trajectory_id) - used)
    for tid in rng.sample(pool, N_UNIFORM):
        items.append(dict(trajectory_id=tid, role="uniform", pair=None, failed=int(runs.set_index("trajectory_id").failed[tid])))
    meta = runs.set_index("trajectory_id")
    for x in items:
        x["agent_config_id"] = meta.agent_config_id[x["trajectory_id"]]
        x["instance_id"] = meta.instance_id[x["trajectory_id"]]
    # ids and chunks: pair members land in chunks c and c + N_CHUNKS // 2
    order = list(range(len(items)))
    rng.shuffle(order)
    chunk_of = {}
    pair_slot = {}
    nxt = 0
    for idx in order:
        x = items[idx]
        if x["role"] == "pair" and x["pair"] in pair_slot:
            chunk_of[idx] = (pair_slot[x["pair"]] + N_CHUNKS // 2) % N_CHUNKS
        else:
            chunk_of[idx] = nxt % N_CHUNKS
            nxt += 1
            if x["role"] == "pair":
                pair_slot[x["pair"]] = chunk_of[idx]
    for n, idx in enumerate(order):
        items[idx]["id"] = f"J{n:03d}"
        items[idx]["chunk"] = chunk_of[idx]
    # load raw trajectories
    index = {}
    for f in sorted(glob.glob(os.path.join(data, "raw_rebench", "*.parquet"))):
        for t in pd.read_parquet(f, columns=["trajectory_id"]).trajectory_id:
            index[t] = f
    need = {x["trajectory_id"] for x in items}
    by_file = {}
    for t in need:
        by_file.setdefault(index[t], []).append(t)
    raw = {}
    for f, ts in by_file.items():
        df = pd.read_parquet(f, columns=["trajectory_id", "trajectory"], filters=[("trajectory_id", "in", ts)])
        raw.update({r.trajectory_id: json.loads(r.trajectory) for r in df.itertuples()})
    os.makedirs(os.path.join(out, "packets"), exist_ok=True)
    chunks = {c: [] for c in range(N_CHUNKS)}
    for idx in order:
        x = items[idx]
        chunks[x["chunk"]].append(render(x["id"], raw[x["trajectory_id"]]))
    for c, texts in chunks.items():
        open(os.path.join(out, "packets", f"chunk_{c:02d}.md"), "w").write("\n".join(texts))
    json.dump(dict(seed=SEED, k=K, items=sorted(items, key=lambda x: x["id"])), open(os.path.join(out, "key.json"), "w"), indent=1)
    sizes = [len(v) for v in chunks.values()]
    pairs_split = all(len({x["chunk"] for x in items if x["pair"] == p}) == 2 for p in range(N_PAIRS))
    print(f"{len(items)} runs, {N_PAIRS} pairs, chunk sizes {min(sizes)}-{max(sizes)}, pair members split: {pairs_split}")
    print("failure rate: pairs 0.50, uniform", round(np.mean([x["failed"] for x in items if x["role"] == "uniform"]), 3))


if __name__ == "__main__":
    main(*sys.argv[1:3])
