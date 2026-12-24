"""Replay-only fidelity check for E3 prefixes whose mismatch list is unknown (diagnostics for the
post-hoc 'state-faithful' row set; docs/decisions.md 2026-12-24). No model calls, no outcomes.

  python scripts/e3_replay_check.py runs/e3_20b [--source runs/exp1] [--workers 4] [--also-known 5]

Rows written before every replay mismatch was recorded (mismatch_list) with more than one mismatch
leave their prefix 'unknown'. A prefix replays the same way in every branch on one machine (status:
'mixed 0'), so one fresh replay of its first k calls on the same pod gives the full list. Writes
<out>/replay_check.jsonl (task, run, k, fidelity); analyze_e3.py uses it. --also-known N replays N
prefixes whose list is already known, to check that the replay gives the same verdict.
"""
import argparse, concurrent.futures as cf, json, sys, threading, time
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_experiment as rx  # noqa: E402

from drw import sandbox  # noqa: E402
from drw.branching import BranchAgent, state_faithful  # noqa: E402
from minisweagent.models.test_models import DeterministicModel  # noqa: E402


class ReplayDone(Exception):
    pass


class StopModel(DeterministicModel):
    def query(self, *a, **k):  # reached only after the k recorded calls were replayed
        raise ReplayDone()


def known(rows):
    return [r for r in rows if "mismatch_list" in (r.get("fidelity") or {}) or (r.get("fidelity") or {}).get("mismatches") == 1]


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("out"); ap.add_argument("--source"); ap.add_argument("--data", default=str(rx.ROOT / "data"))
    ap.add_argument("--workers", type=int, default=4); ap.add_argument("--also-known", type=int, default=5); ap.add_argument("--offline", action="store_true")
    a = ap.parse_args(); out = Path(a.out)
    meta = json.loads((out / "plan_meta.json").read_text()); source = Path(a.source or meta["source_dir"])
    paths = {(j["task"], j["run"]): j["src_traj"] for j in map(json.loads, open(out / "plan.jsonl"))}
    rows = [json.loads(l) for l in open(out / "results.jsonl") if l.strip()]
    by = {}
    for r in rows:
        if not r["faithful"] and r.get("fidelity"):
            by.setdefault((r["task"], r["run"], r["k"]), []).append(r)
    res_path = out / "replay_check.jsonl"
    done = {(x["task"], x["run"], x["k"]) for x in map(json.loads, open(res_path))} if res_path.exists() else set()
    unknown = sorted(p for p, rs in by.items() if not known(rs) and p not in done)
    check = sorted(p for p, rs in by.items() if known(rs) and p not in done)[: a.also_known]
    print(f"{len(by)} unfaithful prefixes; to replay: {len(unknown)} unknown + {len(check)} known (agreement check)")
    rx.OFFLINE = a.offline; rx.LOG_PATH = out / "replay_check.log"
    tasks = rx.load_tasks(a.data); config = yaml.safe_load(rx.CONFIG.read_text())
    env_cfg = {k: v for k, v in config["environment"].items() if k != "environment_class"}
    lock = threading.Lock()

    def one(p):
        t, run, k = p
        task = tasks.loc[t].to_dict(); recorded = json.loads((source / paths[(t, run)]).read_text())["messages"]
        env, agent, t0 = None, None, time.time()
        try:
            env = sandbox.make_agent_env(task["docker_image"], **env_cfg)
            agent = BranchAgent(StopModel(outputs=[], model_name="replay-check", cost_per_call=0.0), env, recorded=recorded, k=int(k),
                                **{**config["agent"], "arm": "control", "output_path": out / "replay_check" / f"{t}-r{run}-k{k}.traj.json", "cost_limit": 0})
            try:
                agent.run(task["problem_statement"])
            except ReplayDone:
                pass
        except Exception as e:  # noqa: BLE001
            rx.log(f"replay check {p} failed: {type(e).__name__}: {e}")
        finally:
            try:
                env and env.cleanup()
            except Exception:  # noqa: BLE001
                pass
        if agent is None or agent.fidelity["calls_replayed"] != int(k):
            return
        f = agent.fidelity
        row = dict(task=t, run=run, k=k, faithful=agent.faithful, fidelity=f, state_faithful=state_faithful(recorded, f),
                   was_known=p in check, wall_s=round(time.time() - t0, 1))
        if p in check:
            row["known_verdicts"] = [state_faithful(recorded, r["fidelity"]) for r in known(by[p])]
        with lock:
            with open(res_path, "a") as fh:
                fh.write(json.dumps(row, default=str) + "\n")
        rx.log(f"replay check {t} r{run} k{k}: faithful={agent.faithful} state_faithful={row['state_faithful']} mismatches={f['mismatches']}")

    with cf.ThreadPoolExecutor(a.workers) as ex:
        list(ex.map(one, unknown + check))
    got = [json.loads(l) for l in open(res_path)] if res_path.exists() else []
    agree = [x for x in got if x.get("was_known")]
    print(f"replayed {len(got)} prefixes; state-faithful {sum(x['state_faithful'] is True for x in got)}, not {sum(x['state_faithful'] is False for x in got)}; "
          f"strictly faithful on this replay {sum(x['faithful'] for x in got)} (should be 0: the branches were not)")
    print(f"agreement check: {sum(all(v == x['state_faithful'] for v in x['known_verdicts']) for x in agree)} of {len(agree)} known prefixes give the same verdict")


if __name__ == "__main__":
    main()
