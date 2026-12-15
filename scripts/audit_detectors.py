"""Content-based check of the waste detectors on a random sample of runs.

For each flagged redundant_view, measure how much of its output was already shown
earlier in the run (share of non-trivial output lines seen before). A true redundant
read should be mostly already seen. Same for exact_repeat (identical by construction)
and repeated_error. Also writes random examples for human review.

Usage: uv run python scripts/audit_detectors.py data/raw results [n_runs]
"""
import glob
import json
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from drw.parse import load_traj, steps_from_messages  # noqa: E402
from drw.waste import WASTE_ORDER, label_run  # noqa: E402

EXCLUDE = ("mini-v0.0.0", "20260219_mini-v2.0.0_gpt-5-2-codex")


def lines_of(obs):
    return {l.strip() for l in obs.splitlines() if len(l.strip()) > 8 and not l.startswith("<")}


def main(raw, out, n_runs=1000):
    random.seed(0)
    ps = [p for p in glob.glob(os.path.join(raw, "*", "trajs", "*", "*.traj.json")) if not any(e in p for e in EXCLUDE)]
    random.shuffle(ps)
    seen_share = {w: [] for w in WASTE_ORDER}
    control = []  # non-flagged view steps, for comparison
    examples = {w: [] for w in WASTE_ORDER}
    for p in ps[:n_runs]:
        steps = label_run(steps_from_messages(load_traj(p)["messages"]))
        seen = set()
        for k, s in enumerate(steps):
            L = lines_of(s["obs"])
            share = len(L & seen) / len(L) if L else None
            if s["wasted"]:
                w = s["waste_primary"]
                if share is not None:
                    seen_share[w].append(share)
                examples[w].append(dict(run=p.split("/")[-4], step=k, cmd=(s["cmd"] or "")[:200],
                                        obs=s["obs"][:300], prev_cmds=[(x["cmd"] or "")[:120] for x in steps[max(0, k - 3):k]]))
            elif s["kind"] == "view" and share is not None:
                control.append(share)
            seen |= L
    summ = {w: dict(n=len(v), mean_output_already_seen=(sum(v) / len(v) if v else None),
                    share_mostly_seen=(sum(x >= 0.8 for x in v) / len(v) if v else None)) for w, v in seen_share.items()}
    summ["control_unflagged_views"] = dict(n=len(control), mean_output_already_seen=sum(control) / len(control),
                                           share_mostly_seen=sum(x >= 0.8 for x in control) / len(control))
    os.makedirs(out, exist_ok=True)
    json.dump(summ, open(os.path.join(out, "detector_audit.json"), "w"), indent=1)
    with open(os.path.join(out, "detector_examples.md"), "w") as f:
        f.write("# Random examples of each waste type (for manual review)\n\n")
        for w, ex in examples.items():
            random.shuffle(ex)
            f.write(f"## {w}\n\n")
            for e in ex[:8]:
                f.write(f"- `{e['run']}` step {e['step']}\n  - previous: {e['prev_cmds']}\n  - cmd: `{e['cmd']}`\n"
                        f"  - output: `{e['obs'][:200].replace(chr(10), ' | ').replace('`', '')}`\n")
            f.write("\n")
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 1000)
