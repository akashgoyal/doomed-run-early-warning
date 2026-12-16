"""Pass/fail variance shares on the latent (logit) scale.

The ANOVA shares in agent_experiments.py treat pass/fail as 0/1. Here a logistic mixed model with
crossed random intercepts for config, task and config x task (where attempts repeat) is fitted by
variational Bayes (statsmodels BinomialBayesMixedGLM); residual variance on the latent scale is
pi^2/3. This is the cross-classified item-response framing of arXiv 2611.41619, applied to our
datasets. Shares = component variance / (sum of components + pi^2/3).

Usage: uv run python scripts/latent_passfail.py data results
"""
import json
import os
import sys

import numpy as np
import pandas as pd
from statsmodels.genmod.bayes_mixed_glm import BinomialBayesMixedGLM

sys.path.insert(0, os.path.dirname(__file__))
from agent_experiments import DATASETS, load  # noqa: E402


def fit(r, interaction):
    d = r[["agent_config_id", "instance_id", "resolved"]].copy()
    d["cell"] = d.agent_config_id + "|" + d.instance_id
    vc = {"config": "0 + C(agent_config_id)", "task": "0 + C(instance_id)"}
    if interaction:
        vc["config_x_task"] = "0 + C(cell)"
    m = BinomialBayesMixedGLM.from_formula("resolved ~ 1", vc, d)
    f = m.fit_vb()
    sd = np.exp(f.vcp_mean)  # posterior means of log SDs, in the order of vc
    var = {k: float(s ** 2) for k, s in zip(vc, sd)}
    tot = sum(var.values()) + np.pi ** 2 / 3
    shares = {k: v / tot for k, v in var.items()}
    shares["residual_latent"] = (np.pi ** 2 / 3) / tot
    return dict(variances=var, shares=shares)


def main(data, results):
    out = {}
    for tag, src, label in DATASETS:
        r = load(data, results, src)
        if r.agent_config_id.nunique() < 2:
            continue
        multi = r.groupby(["agent_config_id", "instance_id"]).size().max() > 1
        res = fit(r, interaction=multi)
        out[tag] = dict(label=label, runs=len(r), **res)
        print(label, {k: round(v, 3) for k, v in res["shares"].items()}, flush=True)
        # written after each dataset: the larger fits take tens of minutes
        json.dump(out, open(os.path.join(results, "agent_level", "latent_passfail.json"), "w"), indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:3])
