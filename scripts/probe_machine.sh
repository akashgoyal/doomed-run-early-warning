#!/usr/bin/env bash
# Print what the intervention experiment needs to know about a GPU machine. Read-only; changes nothing.
#   bash scripts/probe_machine.sh > probe.txt
echo "== GPUs";    nvidia-smi --query-gpu=index,name,memory.total,compute_cap,driver_version --format=csv 2>&1 || echo "nvidia-smi not found"
echo "== GPU links (NVLink/PCIe; matters for splitting one model over 2 GPUs)"; nvidia-smi topo -m 2>&1 | head -12
echo "== CUDA";    nvcc --version 2>/dev/null | tail -1; python3 -c "import torch;print('torch',torch.__version__,'cuda',torch.version.cuda)" 2>/dev/null || echo "no torch"
echo "== CPU / RAM"; nproc; free -g | sed -n 2p
echo "== Disk (task images need ~5 GB each; keep >= 60 GB free)"; df -h / /var/lib/docker 2>/dev/null
echo "== OS";      . /etc/os-release && echo "$PRETTY_NAME"; uname -m
echo "== Docker";  docker --version 2>&1; docker info 2>&1 | grep -E "Server Version|Storage Driver|Docker Root Dir|Runtimes" ; docker info 2>&1 | grep -i nvidia || echo "nvidia container runtime: not listed"
echo "== Tools";   for t in uv python3 git curl; do printf "%s: " $t; command -v $t || echo missing; done
echo "== Network (HTTP status; 000 = blocked)"
for u in https://huggingface.co https://registry-1.docker.io/v2/ https://pypi.org https://github.com; do
  printf "%s %s\n" "$(curl -s -o /dev/null -m 10 -w '%{http_code}' $u)" "$u"; done
