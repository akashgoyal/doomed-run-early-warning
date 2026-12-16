"""Random sample of detector flags from the OpenHands corpus for a spot-check (6 per detector).

Usage: uv run python scripts/sample_oh_audit.py data/raw_openhands results/oh [seed]
"""
import os
import random
import sys

import pyarrow.parquet as pq

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from drw.openhands import steps_from_openhands  # noqa: E402
from drw.waste import WASTE_ORDER, label_run  # noqa: E402


def main(raw, out, seed=0):
    rng = random.Random(seed)
    f = pq.ParquetFile(os.path.join(raw, "trajectories.parquet"))
    rows = f.read_row_group(rng.randrange(f.metadata.num_row_groups), columns=["trajectory_id", "trajectory"]).to_pylist()
    rng.shuffle(rows)
    picked = {w: [] for w in WASTE_ORDER}
    for r in rows:
        st = label_run(steps_from_openhands(list(r["trajectory"])))
        for k, s in enumerate(st):
            for w in WASTE_ORDER:
                if s[f"w_{w}"] and len(picked[w]) < 6 and not any(p[0] == r["trajectory_id"] for p in picked[w]):
                    picked[w].append((r["trajectory_id"], k, st))
        if all(len(v) >= 6 for v in picked.values()):
            break
    with open(os.path.join(out, "label_audit_sample.txt"), "w") as fo:
        for w, items in picked.items():
            for n, (tid, k, st) in enumerate(items):
                fo.write(f"\n######## {w} #{n + 1}  run {tid}  step {k}/{len(st)}\n")
                for j in range(max(0, k - 4), k + 1):
                    s = st[j]
                    mark = ">>" if j == k else "  "
                    flags = [x for x in WASTE_ORDER if s[f"w_{x}"]]
                    fo.write(f"{mark} [{j}] kind={s['kind']} rc={s['returncode']} flags={flags}\n   CMD: {(s['cmd'] or '')[:300]}\n")
                    obs = (s["obs"] or "").strip()
                    fo.write("   OBS: " + (obs[:700] + (" [...] " + obs[-300:] if len(obs) > 1000 else "")).replace("\n", "\n        ") + "\n")
    print({w: len(v) for w, v in picked.items()})


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 0)
