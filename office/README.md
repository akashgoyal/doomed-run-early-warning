# Office GPU run: one command

Everything for the intervention experiment on the office machine (8 × T4) is started by one script. The rest of the repository holds the code it calls.

```bash
bash office/start.sh check      # what is ready and what is missing (changes nothing)
nano office/config.env          # only if needed: weights folder, GPU groups (defaults fit 8 x T4)
bash office/start.sh            # start; also the command to resume after a crash, reboot or stop
bash office/start.sh logs       # follow progress
bash office/start.sh status     # steps done, jobs recorded, server and GPU checks, alerts
bash office/start.sh stop       # graceful: running jobs finish and are saved (servers keep running)
bash office/start.sh stop-all   # also stop the model servers
```

What `start.sh` does, in order. Each step is skipped once done, so rerunning always continues:

| Step | What | Done when |
|---|---|---|
| 1 setup | machine with internet (`BUNDLE` empty, the default): install the Python packages, build llama-server for this machine's GPUs (Docker if usable, else a CUDA toolkit from conda-forge; ~20–40 min), set up the GGUF converter, pull the task images. Without internet: load the offline bundle instead | once |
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

Before the first start:

- **Weights**: the default `MODEL_DIR=../basemodels/openai_gpt-oss-20b` is the `basemodels` folder
  next to the repository. A `.gguf` file there is used as is; safetensors are converted once.
- **Docker** must be usable by your user (`docker info` works without sudo). Every task runs in its
  own container. `check` says if it is not. In a Kubernetes or Jupyter pod this usually needs the
  pod to have access to a Docker daemon; ask your infra team if `check` shows Docker missing.
- **Disk**: the 110 task images need ~150–250 GB under Docker's folder; the GGUF ~13 GB and the
  llama.cpp build ~5 GB under the repository.
- **No internet on the machine**: build an offline bundle elsewhere
  (`ENGINE=llamacpp SKIP=vllm,model bash scripts/offline_bundle.sh make <dir>`, README section 4)
  and set `BUNDLE=<dir>` in `office/config.env`.

To check whether the faster 8-server layout fits (after the first start has built llama-server):
`ENGINE=llamacpp LLAMA_BIN=runs/llama/llama-server LLAMA_PARALLEL=1 LLAMA_EXTRA="-fa on -ctk q8_0 -ctv q8_0" bash scripts/serve_replicas.sh fit "0"`.
