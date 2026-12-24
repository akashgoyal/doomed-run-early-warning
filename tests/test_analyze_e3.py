"""analyze_e3 on simulated branches: recovers the fate share and the oracle AUROC; null case at 0 / 0.5."""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import analyze_e3 as ax  # noqa: E402


def simulate(d: Path, rho: float, mean=0.3, tasks=120, runs=5, m=4, seed=1):
    rng = np.random.default_rng(seed)
    plan, rows = [], []
    for t in range(tasks):
        mu = np.clip(rng.normal(mean, 0.1), 0.05, 0.95)  # task-level success varies
        for r in range(runs):
            for k in (5, 20):
                p = rng.beta(mu * (1 - rho) / rho, (1 - mu) * (1 - rho) / rho) if rho > 0 else mu
                src = bool(rng.random() < p)
                w = int(rng.poisson(2))
                for b in range(m):
                    plan.append(dict(task=f"t{t}", run=r, k=k, b=b, prefix_steps=k, prefix_wasted=w))
                    rows.append(dict(task=f"t{t}", run=r, k=k, b=b, resolved=bool(rng.random() < p), src_resolved=src,
                                     faithful=True, exit_status="Submitted"))
    d.mkdir(parents=True, exist_ok=True)
    (d / "plan.jsonl").write_text("\n".join(json.dumps(x) for x in plan))
    (d / "results.jsonl").write_text("\n".join(json.dumps(x) for x in rows))


def test_recovers_signal(tmp_path):
    simulate(tmp_path / "s", rho=0.4)
    ax.N_BOOT, ax.N_BOOT_OR = 50, 5
    ax.main(str(tmp_path / "s"), str(tmp_path / "o"))
    res = json.loads((tmp_path / "o" / "analysis.json").read_text())["main"]
    for k in ("5", "20"):
        assert 0.25 < res[k]["F"] < 0.55
        # M = 4 branches measure p with noise, so A* is conservative; the beta-binomial value is above it
        assert res[k]["A_star"] > 0.7 and res[k]["A_star"] < res[k]["A_star_implied"] < 0.97
        assert 0.4 < res[k]["waste_rate_auc"] < 0.6


def test_null(tmp_path):
    simulate(tmp_path / "n", rho=0.0)
    ax.N_BOOT, ax.N_BOOT_OR = 50, 5
    ax.main(str(tmp_path / "n"), str(tmp_path / "o"))
    res = json.loads((tmp_path / "o" / "analysis.json").read_text())
    for k in ("5", "20"):
        v = res["main"][k]
        assert abs(v["F"]) < 0.08 and abs(v["A_star"] - 0.5) < 0.06
        assert 0.7 < v["waste_odds_ratio_per_step"] < 1.4
    assert "not decided" in res["reading"]
