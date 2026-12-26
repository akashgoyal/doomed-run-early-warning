import json, subprocess, sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]


def cell(d: Path, waste_shift: float, p_res: float, rng):
    d.mkdir(parents=True)
    rows = []
    for t in range(30):
        tw = rng.normal(0, 0.03)
        for r in range(5):
            steps = 50
            w = int(np.clip(0.1 + waste_shift + tw + rng.normal(0, 0.02), 0, 1) * steps)
            rows.append(dict(task=f"t{t}", arm="control", run=r, resolved=bool(rng.random() < p_res), n_steps=steps, n_wasted=w,
                             prompt_tokens=1000, completion_tokens=100, exit_status="Submitted", error=""))
    (d / "results.jsonl").write_text("".join(json.dumps(x) + "\n" for x in rows))


def test_e4(tmp_path):
    rng = np.random.default_rng(1)
    cell(tmp_path / "m", 0.0, 0.2, rng); cell(tmp_path / "l", 0.02, 0.15, rng); cell(tmp_path / "b", 0.15, 0.3, rng)
    subprocess.run([sys.executable, str(ROOT / "scripts/analyze_e4.py"), str(tmp_path / "out"), f"20b_medium={tmp_path/'m'}",
                    f"20b_low={tmp_path/'l'}", f"120b_medium={tmp_path/'b'}"], check=True, capture_output=True)
    res = json.loads((tmp_path / "out/analysis.json").read_text())
    assert res["tasks"] == 30 and res["cells"]["20b_low"]["runs"] == 150
    assert res["decomposition"]["waste_rank"]["agent"] > res["decomposition"]["waste_rank"]["task"]
    assert res["predictions"]["|effort contrast on waste| < |model contrast|"]
    m = res["model"]["20b_medium->120b_medium"]["waste_rate"]
    assert 0.13 < m["diff"] < 0.17 and m["ci95"][0] > 0.1
