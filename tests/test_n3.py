"""N3 scorer and evaluation against a mock llama-server with the real /completion response shape."""
import gzip
import json
import math
import random
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import n3_eval  # noqa: E402
import n3_score  # noqa: E402

READOUT = {"CONTINUE": 23312, "DELIVER": 38332, "ABORT": 1867}


def mock_server(seen):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append(body)
            # the "monitor": P(ABORT) rises with a number planted in the text; LoRA off = flat scores
            x = float(body["prompt"].split("SIGNAL=")[1].split()[0]) if body["lora"][0]["scale"] else 0.0
            la, lc, ld = math.log(0.3 + 0.6 * x), math.log(0.6 - 0.5 * x + 0.05), math.log(0.05)
            top = [{"id": READOUT["ABORT"], "token": "AB", "logprob": la}, {"id": READOUT["CONTINUE"], "token": "CONT", "logprob": lc},
                   {"id": 11, "token": "x", "logprob": math.log(0.01)}]
            if "DROPDELIVER" not in body["prompt"]:
                top.append({"id": READOUT["DELIVER"], "token": "DEL", "logprob": ld})
            out = json.dumps({"content": "AB", "tokens_evaluated": int(body["prompt"].split("NTOK=")[1].split()[0]),
                              "completion_probabilities": [{"id": READOUT["ABORT"], "token": "AB", "logprob": la, "top_logprobs": top}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def make_windows(path):
    rnd = random.Random(0)
    rows = []
    for agent in range(4):
        for task in range(6):
            for run in range(5):
                failed = rnd.random() < 0.5
                for k in (5, 11):
                    # a score that knows the task (between-task signal) but not the run
                    sig = 0.2 + 0.6 * (task / 5)
                    n = 300 + run
                    rows.append(dict(id=f"a{agent}t{task}r{run}|{k}", trajectory_id=f"a{agent}t{task}r{run}", k=k,
                                     agent_config_id=f"agent{agent}", instance_id=f"task{task}", resolved=int(not failed if task < 3 else rnd.random() < 0.2),
                                     repo_in_stoploss_train=task % 2 == 0, task_in_stoploss_train=False, n_tokens=n, middle_omitted=False,
                                     text=f"<|im_start|>user SIGNAL={sig} NTOK={n} {'DROPDELIVER' if run == 0 else ''} <|im_end|>"))
    with gzip.open(path, "wt") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    return rows


def test_score_and_eval(tmp_path):
    seen = []
    srv = mock_server(seen)
    win = tmp_path / "windows.jsonl.gz"
    rows = make_windows(win)
    meta = tmp_path / "meta.json"
    meta.write_text(json.dumps({"readout_token_ids": READOUT}))
    url = f"http://127.0.0.1:{srv.server_port}"
    out = tmp_path / "scores.jsonl"
    n3_score.main(["--windows", str(win), "--meta", str(meta), "--servers", f"{url},{url}", "--out", str(out), "--limit", "50"])
    n3_score.main(["--windows", str(win), "--meta", str(meta), "--servers", url, "--out", str(out)])  # resumes
    scores = [json.loads(ln) for ln in out.read_text().splitlines()]
    assert len(scores) == len(rows) == len({s["id"] for s in scores})
    assert all(b["lora"] == [{"id": 0, "scale": 1.0}] and b["n_predict"] == 1 and not b["cache_prompt"] for b in seen)
    s0 = next(s for s in scores if s["id"] == "a0t0r1|5")
    exp = 0.3 + 0.6 * 0.2
    assert abs(s0["p_abort"] - exp / (exp + 0.6 - 0.1 + 0.05 + 0.05)) < 1e-9 and s0["n_missing"] == 0
    assert all(s["n_missing"] == 1 for s in scores if "r0|" in s["id"])  # DELIVER not in the top list -> bounded, counted
    assert all(s["tokens_evaluated"] == s["n_tokens"] for s in scores)
    base = tmp_path / "scores_base.jsonl"
    n3_score.main(["--windows", str(win), "--meta", str(meta), "--servers", url, "--out", str(base), "--limit", "20", "--lora-scale", "0"])
    n3_eval.main([str(win), str(out), str(tmp_path / "res"), "--base-scores", str(base), "--boot", "200"])
    res = json.loads((tmp_path / "res" / "analysis.json").read_text())
    assert res["checks"]["missing"] == 0 and res["checks"]["token_count_mismatch"] == 0
    assert res["checks"]["readout_outside_top"] == len(rows) // 5
    r5 = res["by_k"]["5"]
    assert abs(r5["same_agent_task"]["auroc"] - 0.5) < 0.06  # score knows the task, not the run: about chance
    assert r5["pooled"]["auroc"] > 0.6 and r5["pooled"]["ci95"][0] < r5["pooled"]["auroc"] < r5["pooled"]["ci95"][1]
    assert res["by_k_held_out_repos"]["5"]["tasks"] == 3
    assert res["lora_check"]["windows"] == 20 and res["lora_check"]["mean_abs_diff"] > 0.05
    assert "same agent & task" in (tmp_path / "res" / "summary.md").read_text()
    srv.shutdown()
