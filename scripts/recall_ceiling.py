"""Could low detector recall hide a run-level signal? An attenuation bound.

The audits put v2 recall at about 0.32 (results/labelling_v2/scores.json). Suppose each run has a
true wasted-step count T and the detector catches each wasted step with probability `recall`,
independently (missing at random among wasted steps; an assumption, stated in the paper). We take
T = round(detected / recall), draw detected' ~ Binomial(T, recall), and measure how well the
detected waste rate tracks the true one *within* (config, task) groups: the pooled Pearson
correlation of group-demeaned rates, rho.

Under a binormal model AUROC = Phi(d / sqrt 2), and measurement noise shrinks d by rho. So the
largest true within-group AUROC consistent with the observed pooled upper bound (from
run_level_null.json) is Phi(d_obs_upper / rho / sqrt 2).

Usage: uv run python scripts/recall_ceiling.py data results
"""
import json
import os
import sys

import numpy as np
import pandas as pd
from scipy.stats import norm

sys.path.insert(0, os.path.dirname(__file__))
from run_level_null import TAGS, load  # noqa: E402

RECALLS = [0.2, 0.32, 0.45]
N_SIM = 20


def within_corr(r, recall, rng):
    d = r.n_wasted2_final.values
    n = r.n_steps.clip(lower=1).values
    T = np.round(d / recall).astype(int)
    T = np.maximum(T, d)
    out = []
    keys = r.agent_config_id.astype(str) + "|" + r.instance_id.astype(str)
    for _ in range(N_SIM):
        dd = rng.binomial(T, recall)
        a, b = T / np.maximum(n, T), dd / np.maximum(n, T)
        s = pd.DataFrame(dict(k=keys.values, a=a, b=b))
        s = s[s.groupby("k").k.transform("size") >= 2]
        s["a"] -= s.groupby("k").a.transform("mean")
        s["b"] -= s.groupby("k").b.transform("mean")
        out.append(np.corrcoef(s.a, s.b)[0, 1])
    return float(np.mean(out))


def main(data, results):
    nul = json.load(open(os.path.join(results, "agent_level", "run_level_null.json")))
    up = {c: nul[c]["pooled"]["ci95"][1] for c in ["waste_v2"]}
    R = {"observed_pooled_upper": up, "by_recall": {}}
    rng = np.random.default_rng(0)
    frames = {t: load(data, t) for t in TAGS}
    for rec in RECALLS:
        rhos = {t: within_corr(r, rec, rng) for t, r in frames.items()}
        w = {t: len(r) for t, r in frames.items()}
        rho = sum(rhos[t] * w[t] for t in TAGS) / sum(w.values())
        d_obs = np.sqrt(2) * norm.ppf(up["waste_v2"])
        ceil = float(norm.cdf(d_obs / rho / np.sqrt(2)))
        R["by_recall"][rec] = dict(rho_by_dataset=rhos, rho_pooled=rho, true_auroc_upper=ceil)
        print(f"recall {rec}: within-group rho {rho:.3f} {({t: round(v, 3) for t, v in rhos.items()})} "
              f"-> true AUROC upper {ceil:.3f}", flush=True)
    json.dump(R, open(os.path.join(results, "agent_level", "recall_ceiling.json"), "w"), indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:3])
