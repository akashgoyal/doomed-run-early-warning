"""Why are E3 replays unfaithful? Diagnostics only: no analysis uses this.

  python scripts/e3_fidelity.py runs/e3_20b [--source runs/exp1] [--examples 12]

Faithful share by k and by task; how the first mismatch shows (header, return code, number of
observations, output); the recorded command at the first mismatch (from the source trajectory);
for rows written after 2026-12-24 also the first differing line (masked, recorded vs replayed).
"""
import argparse, collections, json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from drw.branching import call_units, state_faithful  # noqa: E402


def command_of(source: Path, plan: dict, row: dict) -> str:
    fm = row["fidelity"].get("first_mismatch") or {}
    try:
        msgs = json.loads((source / plan[(row["task"], row["run"])]).read_text())["messages"]
        u = call_units(msgs)[fm["call"] - 1]
        acts = (u["message"].get("extra") or {}).get("actions") or []
        cmd = acts[fm.get("command", 0)].get("command", "") if acts else u["message"].get("content", "")[-200:]
        return " ".join(str(cmd).split())[:140]
    except Exception as e:  # noqa: BLE001
        return f"<{type(e).__name__}>"


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("out"); ap.add_argument("--source"); ap.add_argument("--examples", type=int, default=12)
    a = ap.parse_args(); out = Path(a.out)
    meta = json.loads((out / "plan_meta.json").read_text()); source = Path(a.source or meta["source_dir"])
    plan = {(j["task"], j["run"]): j["src_traj"] for j in map(json.loads, open(out / "plan.jsonl"))}
    rows = [json.loads(l) for l in open(out / "results.jsonl") if l.strip()]
    print(f"{len(rows)} branch jobs, faithful {sum(r['faithful'] for r in rows)}")
    byk = collections.defaultdict(lambda: [0, 0])
    for r in rows: byk[r["k"]][0] += r["faithful"]; byk[r["k"]][1] += 1
    print("faithful by k:", {k: f"{f}/{n}" for k, (f, n) in sorted(byk.items())})
    pre = collections.defaultdict(set)
    for r in rows: pre[(r["task"], r["run"], r["k"])].add(r["faithful"])
    print(f"prefixes: {len(pre)}; all branches faithful {sum(v == {True} for v in pre.values())}; "
          f"none {sum(v == {False} for v in pre.values())}; mixed (same prefix, some faithful) {sum(len(v) == 2 for v in pre.values())}")
    bad = [r for r in rows if not r["faithful"]]
    kinds = collections.Counter()
    for r in bad:
        f = r["fidelity"]; fm = f.get("first_mismatch") or {}
        kinds["header differs" if f.get("header_matches") is False else "not all k calls replayed" if f.get("calls_replayed") != f.get("k")
              else "observation count" if "count" in fm else "return code" if fm.get("returncode", [0, 0])[0] != fm.get("returncode", [0, 0])[1]
              else "output only"] += 1
    print("unfaithful, first sign:", dict(kinds))
    print("first mismatch at call:", sorted(collections.Counter((r["fidelity"].get("first_mismatch") or {}).get("call") for r in bad).items(), key=lambda x: (x[0] is None, x[0] or 0))[:15])
    bt = collections.defaultdict(lambda: [0, 0])
    for r in rows: bt[r["task"]][0] += r["faithful"]; bt[r["task"]][1] += 1
    print("faithful by task:", " ".join(f"{t.split('__')[-1][:22]}={f}/{n}" for t, (f, n) in sorted(bt.items(), key=lambda x: x[1][0] / x[1][1])))
    verdict = collections.Counter()
    for r in bad:
        try:
            verdict[state_faithful(json.loads((source / plan[(r["task"], r["run"])]).read_text())["messages"], r["fidelity"])] += 1
        except Exception:  # noqa: BLE001
            verdict["source missing"] += 1
    print("unfaithful replays whose mismatches are all in read-only commands (post hoc 'state-faithful'):",
          {"yes": verdict[True], "no": verdict[False], "unknown (old row, several mismatches)": verdict[None]})
    cmds = collections.Counter(command_of(source, plan, r).split(" ")[0] for r in bad)
    print("first word of the command at the first mismatch:", cmds.most_common(12))
    seen = set()
    print("examples (one per task, run, call):")
    for r in bad:
        fm = r["fidelity"].get("first_mismatch") or {}; key = (r["task"], r["run"], fm.get("call"))
        if key in seen: continue
        seen.add(key)
        print(f"- {r['task'].split('__')[-1][:28]} r{r['run']} k{r['k']} call {fm.get('call')} rc {fm.get('returncode') or fm.get('count')}: {command_of(source, plan, r)}")
        if "rec" in fm: print(f"    line {fm['diff_line']} of {fm['lines_rec_new']}: rec {fm['rec']!r}\n                          new {fm['new']!r}")
        if len(seen) >= a.examples: break


if __name__ == "__main__":
    main()
