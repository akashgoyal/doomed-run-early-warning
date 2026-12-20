# Office GPU run: one command

Everything for the intervention experiment on the office machine (8 × T4, no internet) is started by
one script. The rest of the repository holds the code it calls.

```bash
nano office/config.env          # once: BUNDLE path, MODEL_DIR, GPU groups (defaults fit 8 x T4)
bash office/start.sh            # start; also the command to resume after a crash, reboot or stop
bash office/start.sh logs       # follow progress
bash office/start.sh status     # steps done, jobs recorded, server and GPU checks, alerts
bash office/start.sh stop       # graceful: running jobs finish and are saved (servers keep running)
bash office/start.sh stop-all   # also stop the model servers
```

What `start.sh` does, in order. Each step is skipped once done, so rerunning always continues:

| Step | What | Done when |
|---|---|---|
| 1 setup | load the offline bundle: task images into Docker, `.venv`, llama-server, converter | once |
| 2 checks | GPUs (`nvidia-smi`), Docker usable, free disk ≥ `MIN_FREE_GB` | every start |
| 3 servers | start one gpt-oss-20b server per GPU group (weights from `MODEL_DIR`, converted to GGUF on first start), tool-call test; reused if already healthy | every start |
| 4 gold | gold patch resolves each task, empty patch does not → `runs/gold_check/tasks_ok.txt` | once |
| 5 pilot | 20 dev tasks × 2 runs × 2 arms. Stops if control resolves under 15% (pre-registered switch rule; your decision) | once |
| 6 main | confirmatory run (tasks passing gold × 5 runs × 2 arms), with the experiment monitor and GPU monitor in the background | all jobs recorded |
| 7 analysis | arm comparison → `runs/exp1/analysis.json` | once |

It runs in the background (`nohup`), so closing the terminal or SSH session does not stop it. It does
not survive a reboot: after one, run `bash office/start.sh` again.

Where things are:

| File | Contents |
|---|---|
| `runs/office/start.log` | everything the script did |
| `runs/office/state/` | one marker per finished step (delete one to redo that step) |
| `runs/office/monitor_*.log` | experiment monitor (every 15 min) and GPU monitor (every 5 min) |
| `runs/exp1/results.jsonl` | one line per finished job; `runs/exp1/snapshots/` has copies every 30 min |
| `runs/exp1/runner.log` | each job, error and server move |
| `runs/servers/` | server logs, commands, `gpu_status.json` |

Before the first start: the offline bundle must be on the machine (made on an internet machine with
`ENGINE=llamacpp SKIP=vllm,model bash scripts/offline_bundle.sh make <dir>`, see README section 4),
and Docker must be usable by your user. To check whether the faster 8-server layout fits:
`ENGINE=llamacpp LLAMA_BIN=<bundle>/llama/llama-server LLAMA_PARALLEL=1 LLAMA_EXTRA="-fa on -ctk q8_0 -ctv q8_0" bash scripts/serve_replicas.sh fit "0"`.
