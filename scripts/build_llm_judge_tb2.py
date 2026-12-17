"""Packets for the LLM-judge replication on Terminal-Bench 2 (pre-specified in docs/decisions.md,
2026-12-17, N2b). Same design as build_llm_judge.py: runs alive after K steps, N_PAIRS (agent, task)
groups with both outcomes (one failed and one solved run each, sent to different chunks), plus
N_UNIFORM runs drawn uniformly. No agent name, outcome or metadata in the packets. The task text
is the same canonical wording for every run of a task (see canonical_tasks).

Usage: uv run python scripts/build_llm_judge_tb2.py data results/llm_judge_tb2
"""
import glob
import json
import os
import random
import re
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))
from build_llm_judge import CMD_CLIP, OBS_CLIP, TASK_CLIP, clip  # noqa: E402
from drw.tb2 import steps_from_tb2  # noqa: E402
from drw.tb2_tools import steps_from_tools  # noqa: E402

SEED = 43
K = 10
N_PAIRS = 120
N_UNIFORM = 120
N_CHUNKS = 20
ROOT = "raw_tb2/submissions/terminal-bench/2.0"
TASK_RE = re.compile(r"Task Description:\s*(.*?)(?:\n\s*Current [Tt]erminal [Ss]tate:|$)", re.S)


CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]|\x1b\[[0-9;?]*[A-Za-z]")


def canonical_tasks(data, runs):
    """One task text per task, taken from a Terminus-2 run's "Task Description" section, so every
    packet shows the same wording whatever the agent's scaffold (some harnesses prepend their own
    preamble, which would identify the agent)."""
    out = {}
    t2 = runs[runs.dataset == "tb2"].sort_values("trajectory_id")
    for tid, inst in zip(t2.trajectory_id, t2.instance_id):
        if inst in out:
            continue
        traj = json.load(open(traj_path(data, tid)))
        first = next((e for e in traj["steps"] if e.get("source") == "user"), None)
        m = TASK_RE.search(str((first or {}).get("message") or ""))
        if m:
            out[inst] = m.group(1).strip()
    # fallback for tasks with no Terminus-2 run: a harness whose first message is the bare task
    bare = ("WozCode__", "ClaudeCode__", "Gemini_CLI__", "vix__", "NexAU-AHE__")
    th = runs[(runs.dataset == "tb2h") & runs.agent_config_id.str.startswith(bare)].sort_values("trajectory_id")
    for tid, inst in zip(th.trajectory_id, th.instance_id):
        if inst in out:
            continue
        traj = json.load(open(traj_path(data, tid)))
        first = next((e for e in traj["steps"] if e.get("source") == "user"), None)
        msg = str((first or {}).get("message") or "").strip()
        if msg:
            out[inst] = msg
    return out


def task_text(txt):
    txt = CTRL_RE.sub("", txt)
    return txt if len(txt) <= TASK_CLIP else txt[:TASK_CLIP] + f" [... {len(txt) - TASK_CLIP} chars cut ...]"


def steps(traj):
    keystrokes = any(tc.get("function_name") == "bash_command" for e in traj.get("steps") or [] if isinstance(e, dict)
                     for tc in (e.get("tool_calls") or []))
    return steps_from_tb2(traj) if keystrokes else steps_from_tools(traj)


def render(i, traj, task):
    out = [f"=== RUN {i} ===", "TASK:", task_text(task), "", f"FIRST {K} STEPS:"]
    for j, s in enumerate(steps(traj)[:K]):
        rc = s.get("returncode")
        rc = "n/a" if rc is None else rc
        cmd = s.get("cmd")
        cmd = "<no executable action>" if cmd in (None, "", "None") else clip(cmd, CMD_CLIP)
        out += [f"--- step {j} | exit {rc}", f"$ {CTRL_RE.sub('', cmd)}", CTRL_RE.sub("", clip(s.get("obs") or "", OBS_CLIP))]
    out.append("")
    return "\n".join(out)


def traj_path(data, tid):
    cfg, trial = tid.split("/", 1)
    hits = glob.glob(os.path.join(data, ROOT, cfg, "*", trial, "agent", "trajectory.json"))
    assert len(hits) == 1, (tid, hits)
    return hits[0]


def main(data, out):
    rng = random.Random(SEED)
    cols = ["trajectory_id", "instance_id", "agent_config_id", "resolved", "n_steps"]
    runs = pd.concat([pd.read_parquet(os.path.join(data, f"{t}_runs.parquet"), columns=cols).assign(dataset=t)
                      for t in ("tb2", "tb2h")], ignore_index=True)
    runs = runs[runs.resolved.notna() & (runs.n_steps > K)].copy()
    runs["failed"] = (~runs.resolved.astype(bool)).astype(int)
    g = runs.groupby(["agent_config_id", "instance_id"]).failed.agg(["min", "max"])
    mixed = sorted(g[(g["min"] == 0) & (g["max"] == 1)].index.tolist())
    items = []
    for gi, (c, t) in enumerate(rng.sample(mixed, N_PAIRS)):
        r = runs[(runs.agent_config_id == c) & (runs.instance_id == t)]
        f = rng.choice(sorted(r[r.failed == 1].trajectory_id))
        s = rng.choice(sorted(r[r.failed == 0].trajectory_id))
        items += [dict(trajectory_id=f, role="pair", pair=gi, failed=1), dict(trajectory_id=s, role="pair", pair=gi, failed=0)]
    meta = runs.set_index("trajectory_id")
    pool = sorted(set(runs.trajectory_id) - {x["trajectory_id"] for x in items})
    for tid in rng.sample(pool, N_UNIFORM):
        items.append(dict(trajectory_id=tid, role="uniform", pair=None, failed=int(meta.failed[tid])))
    for x in items:
        x["agent_config_id"] = meta.agent_config_id[x["trajectory_id"]]
        x["instance_id"] = meta.instance_id[x["trajectory_id"]]
        x["dataset"] = meta.dataset[x["trajectory_id"]]
    order = list(range(len(items)))
    rng.shuffle(order)
    chunk_of, pair_slot, nxt = {}, {}, 0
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
        items[idx]["id"] = f"T{n:03d}"
        items[idx]["chunk"] = chunk_of[idx]
    os.makedirs(os.path.join(out, "packets"), exist_ok=True)
    os.makedirs(os.path.join(out, "labels"), exist_ok=True)
    tasks = canonical_tasks(data, runs)
    missing = sorted({x["instance_id"] for x in items} - set(tasks))
    assert not missing, missing
    chunks = {c: [] for c in range(N_CHUNKS)}
    for idx in order:
        x = items[idx]
        chunks[x["chunk"]].append(render(x["id"], json.load(open(traj_path(data, x["trajectory_id"]))), tasks[x["instance_id"]]))
    for c, texts in chunks.items():
        open(os.path.join(out, "packets", f"chunk_{c:02d}.md"), "w").write("\n".join(texts))
    json.dump(dict(seed=SEED, k=K, items=sorted(items, key=lambda x: x["id"])), open(os.path.join(out, "key.json"), "w"), indent=1)
    ins = open(os.path.join(os.path.dirname(out.rstrip("/")), "llm_judge", "INSTRUCTIONS.md")).read()
    ins = (ins.replace("the GitHub issue the agent was asked to fix (TASK)", "the terminal task the agent was asked to complete (TASK)")
              .replace("**first 20 steps**", f"**first {K} steps**").replace("after step 20", f"after step {K}")
              .replace("the agent's final patch was checked against hidden\ntests", "the final state of the machine was checked by the task's\nhidden tests")
              .replace("the **final patch FAILS** the hidden tests", "the run **FAILS** the task's hidden tests")
              .replace("About half of these runs fail.", "Roughly half of these runs fail.")
              .replace("whether it reproduced the bug", "whether it has inspected the environment and verified its work")
              .replace("whether the issue looks hard to fix fully", "whether the task looks hard to complete fully")
              .replace('"J000"', '"T000"'))
    open(os.path.join(out, "INSTRUCTIONS.md"), "w").write(ins)
    sizes = [len(v) for v in chunks.values()]
    split = all(len({x["chunk"] for x in items if x["pair"] == p}) == 2 for p in range(N_PAIRS))
    print(f"{len(items)} runs, {N_PAIRS} pairs, chunk sizes {min(sizes)}-{max(sizes)}, pair members split: {split}")
    print("uniform failure rate", round(np.mean([x["failed"] for x in items if x["role"] == "uniform"]), 3),
          "| datasets", pd.Series([x["dataset"] for x in items]).value_counts().to_dict())


if __name__ == "__main__":
    main(*sys.argv[1:3])
