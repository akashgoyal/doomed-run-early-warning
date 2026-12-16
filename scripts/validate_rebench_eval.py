"""Check src/drw/rebench_eval.py against published SWE-rebench outcomes.

For a seeded sample of Python tasks, rescore published leaderboard patches (up to K resolved and
K unresolved per task, any scaffold) plus the gold patch and an empty patch, and report agreement
with the published `resolved` flag. Images are pulled one task at a time and removed afterwards.

Usage: uv run python scripts/validate_rebench_eval.py data results [n_tasks] [k]
"""
import glob
import json
import os
import subprocess
import sys

import pandas as pd
import pyarrow.compute as pc
import pyarrow.parquet as pq

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from drw.rebench_eval import evaluate  # noqa: E402

SEED = 3


def main(data, out, n_tasks=6, k=4):
    tasks = pd.concat([pd.read_parquet(f) for f in glob.glob(os.path.join(data, "rebench_tasks", "*.parquet"))])
    tasks = tasks.drop_duplicates("instance_id").set_index("instance_id")
    ids = sorted(set(pd.read_parquet(os.path.join(data, "rebench_runs.parquet")).instance_id))
    pick = pd.Series(ids).sample(n_tasks, random_state=SEED).tolist()
    rows = []
    for iid in pick:
        task = tasks.loc[iid].to_dict()
        parts = []
        for f in sorted(glob.glob(os.path.join(data, "raw_rebench", "py-*.parquet"))):
            tb = pq.read_table(f, columns=["instance_id", "agent_config_id", "resolved", "model_patch"])
            parts.append(tb.filter(pc.equal(tb["instance_id"], iid)).to_pandas())
        d = pd.concat(parts)
        samp = pd.concat([g.sample(min(k, len(g)), random_state=SEED) for _, g in d.groupby("resolved")])
        cases = [("gold", 1, task["patch"]), ("empty", 0, "")] + \
                [(r.agent_config_id, int(r.resolved), r.model_patch or "") for r in samp.itertuples()]
        subprocess.run(["docker", "pull", "-q", task["docker_image"]], capture_output=True, timeout=1800)
        for name, pub, patch in cases:
            e = evaluate(task, patch)
            rows.append(dict(instance_id=iid, source=name, published=pub, ours=int(e["resolved"]),
                             error=e.get("error", ""), f2p=f"{e.get('f2p_passed')}/{e.get('f2p_total')}",
                             p2p=f"{e.get('p2p_passed')}/{e.get('p2p_total')}"))
            print(rows[-1], flush=True)
        subprocess.run(["docker", "rmi", "-f", task["docker_image"]], capture_output=True)
    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(out, "rebench_eval_validation.csv"), index=False)
    pub = df[~df.source.isin(["gold", "empty"])]
    summ = dict(tasks=pick, published_patches=len(pub), agree=int((pub.published == pub.ours).sum()),
                gold_resolved=int(df[df.source == "gold"].ours.sum()), empty_resolved=int(df[df.source == "empty"].ours.sum()),
                disagreements=pub[pub.published != pub.ours].to_dict("records"))
    json.dump(summ, open(os.path.join(out, "rebench_eval_validation.json"), "w"), indent=1)
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    a = sys.argv[1:]
    main(a[0], a[1], *(int(x) for x in a[2:]))
