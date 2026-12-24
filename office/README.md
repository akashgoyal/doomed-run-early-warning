# Office GPU run: one command

Everything for the intervention experiment on the office machine (8 × T4) is started by one script. The rest of the repository holds the code it calls.

```bash
bash office/start.sh check      # what is ready and what is missing (changes nothing)
nano office/config.env          # only if needed: weights folder, GPU groups (defaults fit 8 x T4)
bash office/start.sh            # start; also the command to resume after a crash, reboot or stop
bash office/start.sh logs       # follow progress
bash office/start.sh status     # steps done, jobs recorded, server and GPU checks, alerts
bash office/start.sh pull       # download all task images now (start does it too); resumable
bash office/start.sh start e3_20b   # a campaign (office/campaigns/*.env): exp1b, e3_20b, e3_120b, e4_*
bash office/start.sh stop       # graceful: running jobs finish and are saved (servers keep running)
bash office/start.sh stop-all   # also stop the model servers
```

What `start.sh` does, in order. Each step is skipped once done, so rerunning always continues:

| Step | What | Done when |
|---|---|---|
| 1 setup | machine with internet (`BUNDLE` empty, the default): install the Python packages, build llama-server for this machine's GPUs (Docker if usable, else a CUDA toolkit from conda-forge; ~20–40 min), set up the GGUF converter, pull the task images. Without internet: load the offline bundle instead | once |
| 2 checks | GPUs (`nvidia-smi`), sandbox (Docker, else udocker), free disk ≥ `MIN_FREE_GB`; once: sandbox self-test on a real task image | every start |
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
- **No Docker needed.** If Docker is not usable (the usual case in a pod), tasks run with
  [udocker](https://github.com/indigo-dc/udocker): it pulls the same task images, unpacks each job's
  copy into a folder and runs commands through PRoot. No daemon, no root, nothing for infra to
  approve. It is installed with pip on the first start, and a self-test runs one real task image
  before anything else (`bash office/start.sh selftest` runs it on its own). Run as a normal user,
  not root. Put `UDOCKER_DIR` in `office/config.env` on the large disk. Each job and each patch test
  unpacks its own copy (~40 s, ~5 GB while it runs, deleted after). Commands run somewhat slower
  under PRoot than in Docker; both arms run the same way, and the pilot shows whether the 60 s
  command limit is hit more often.
- **Company network (proxy, blocked sites)?** Run `bash office/start.sh check`. It makes the real
  requests a download makes and shows who refused each one, re-tried with curl. It also looks through
  this machine's uv/pip/conda/npm/docker settings for company mirrors (Artifactory, Nexus) and tests
  each for the task images. When one works, it prints the exact `IMAGE_MIRROR=...` line. Then fill
  in the mirror section of `office/config.env`:
  `PIP_INDEX_URL` (Python packages; uv uses it too), `CONDA_CHANNEL` (conda-forge mirror for the
  CUDA build), `IMAGE_MIRROR` (Docker Hub proxy for the task images), `CA_BUNDLE` (company root CA,
  if downloads fail with certificate errors). Logins go in `office/secrets.env`
  (`cp office/secrets.env.example office/secrets.env`; git ignores it): `DRW_REGISTRY_USER` and
  `DRW_REGISTRY_PASSWORD` (an API key) for the registry, or index URLs with a token. The login is
  only sent to the `IMAGE_MIRROR` host. With a Python mirror, the pinned versions and their sha256
  hashes from `uv.lock` are installed from it, so the mirror must serve the same files.
  The task images are public SWE-rebench images on Docker Hub; a company registry will not have
  them until they are copied in once (next section). `bash office/start.sh images` lists which ones
  the registry (IMAGE_MIRROR) has.
  If no mirror is found, ask infra for an Artifactory/Nexus remote repository of Docker Hub, or for
  access to `registry-1.docker.io`, `auth.docker.io` and `production.cloudflare.docker.com`.
- **Disk**: the 110 task images need ~60–100 GB as udocker layers (~150–250 GB in Docker), plus
  ~5 GB per running job; the GGUF ~13 GB and the llama.cpp build ~5 GB under the repository.
- **No internet on the machine**: build an offline bundle elsewhere
  (`ENGINE=llamacpp SKIP=vllm,model bash scripts/offline_bundle.sh make <dir>`, README section 4)
  and set `BUNDLE=<dir>` in `office/config.env`.

## Task images when only GitHub is reachable (the office pod)

The pod reaches github.com but no container registry, so the 110 task images are kept as releases
of this repository. The workflow `.github/workflows/mirror-task-images.yml` copies them from Docker
Hub on GitHub's own machines (8 in parallel, ~1 minute per image, ~20 minutes in all); it runs when
`office/github_images.conf` or `office/task_images.txt` changes on `main`, skips finished images,
and writes its result to the branch `task-images-status` (`STATUS.md`: "N of 110 complete", plus
one log per job). One release per image (`img-<hash>`, title = image name; layout in
`src/drw/github_images.py`); every layer is checked against its sha256 when the pod assembles it.

On the pod:
1. In `office/config.env`: `IMAGE_MIRROR=github:akashgoyal/doomed-run-early-warning`.
2. No token is needed while the repository is public (downloads use the public release links). If
   it is made private, put `GITHUB_TOKEN=<token>` in `office/secrets.env` (a fine-grained token with
   "Contents: read" on this repository), or rely on the login git already uses for `git pull`.
3. `bash office/start.sh check` ("github release files" must show OK),
   `bash office/start.sh images` (should say 110 of 110), then `selftest`, then `start`.

The releases take ~150 GB of GitHub storage (no limit for release files); delete them after the
experiment if you like (they are prereleases named `img-...`).

## Copying the task images into your company registry (alternative)

The pod cannot reach Docker Hub, so the 110 task images (`office/task_images.txt`, ~60–100 GB) are
copied into your Artifactory once, from a machine that reaches both Docker Hub and Artifactory
(usually a laptop on the company VPN). It needs only `python3`: no Docker, no packages.

1. **Get a place to push to.** Ask the Artifactory admins for a *local Docker repository* you can
   deploy to (e.g. `docker-local`; ~100 GB), and create an API key / identity token in your
   Artifactory profile. Note the registry address, e.g. `artifactory.company.com/docker-local`
   (some setups use the URL form `https://artifactory.company.com/artifactory/api/docker/docker-local`).
2. **On that machine:** clone the repository (or copy `office/` and `src/drw/`), then
   `cp office/secrets.env.example office/secrets.env` and fill in `DRW_REGISTRY_USER` and
   `DRW_REGISTRY_PASSWORD` (the API key). Optional: a free Docker Hub account in `DOCKERHUB_USER` /
   `DOCKERHUB_TOKEN` (anonymous downloads are limited to about 100 images per 6 hours; without a
   login the copy waits out the limit by itself, so it just takes longer).
3. **Copy:** `bash office/copy_images.sh artifactory.company.com/docker-local`.
   Each image is streamed from Docker Hub into Artifactory (nothing stored locally), keeps its name
   (`.../docker-local/swerebench/sweb.eval...:latest`), and layers already there are skipped. Stop it
   any time and run the same command again: finished images are skipped and failed ones retried.
   Roughly 1 GB a minute on a good connection (one task image of 1.4 GB took 55 s in a test).
   - *No machine reaches both?* Two steps with a disk in between:
     `bash office/copy_images.sh dir:/big/disk/drw-images` where Docker Hub works, then
     `FROM=dir:/big/disk/drw-images bash office/copy_images.sh artifactory.company.com/docker-local`
     where Artifactory works. Shared layers are stored once in the folder.
   - *Prefer Docker or skopeo?* Same result:
     `while read -r i; do case $i in \#*|"") continue;; esac; docker pull "$i" && docker tag "$i" REG/"$i" && docker push REG/"$i" && docker rmi "$i" REG/"$i"; done < office/task_images.txt`
     (after `docker login REG`), or `skopeo copy docker://docker.io/$i docker://REG/$i` per image.
4. **On the pod:** set `IMAGE_MIRROR=artifactory.company.com/docker-local` in `office/config.env`, put
   the same login in `office/secrets.env`, then `bash office/start.sh images` (should say 110 of 110),
   `bash office/start.sh selftest`, and `bash office/start.sh start`.

To check whether the faster 8-server layout fits (after the first start has built llama-server):
`ENGINE=llamacpp LLAMA_BIN=runs/llama/llama-server LLAMA_PARALLEL=1 LLAMA_EXTRA="-fa on -ctk q8_0 -ctv q8_0" bash scripts/serve_replicas.sh fit "0"`.
