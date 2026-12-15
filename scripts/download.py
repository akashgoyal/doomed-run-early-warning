"""Download mini-SWE-agent trajectories + per-instance eval reports for SWE-bench Verified.

Source: the public SWE-bench experiments S3 bucket (anonymous access), as listed in
github.com/SWE-bench/experiments evaluation/verified/*/metadata.yaml.

Usage: uv run python scripts/download.py <experiments_repo_dir> <out_dir>
Only trajs/*.traj.json (v1+) or trajs/*.traj (v0.0.0) and logs/*/report.json are fetched (test_output is skipped).
"""
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from glob import glob

import boto3
import yaml
from botocore import UNSIGNED
from botocore.config import Config

s3 = boto3.client("s3", config=Config(signature_version=UNSIGNED, max_pool_connections=32))


def submissions(exp_dir):
    out = []
    for m in sorted(glob(os.path.join(exp_dir, "evaluation/verified/*/metadata.yaml"))):
        md = yaml.safe_load(open(m)) or {}
        tags = md.get("tags") or {}
        if tags.get("agent") != "mini-SWE-agent":
            continue
        trajs = (md.get("assets") or {}).get("trajs") or ""
        if not trajs.startswith("s3://"):
            continue
        bucket, key = trajs[5:].split("/", 1)
        prefix = key.rsplit("/trajs", 1)[0] + "/"
        out.append(dict(name=os.path.basename(os.path.dirname(m)), bucket=bucket, prefix=prefix,
                        info=md.get("info") or {}, tags=tags))
    return out


def fetch(sub, out_dir):
    dest = os.path.join(out_dir, sub["name"])
    os.makedirs(dest, exist_ok=True)
    keys = []
    for pg in s3.get_paginator("list_objects_v2").paginate(Bucket=sub["bucket"], Prefix=sub["prefix"]):
        for o in pg.get("Contents", []):
            k = o["Key"]
            if k.endswith((".traj.json", ".traj", "/report.json")) or "/sb-cli-reports/" in k:
                keys.append(k)

    def one(k):
        rel = os.path.relpath(k, sub["prefix"])
        p = os.path.join(dest, rel)
        if os.path.exists(p):
            return
        os.makedirs(os.path.dirname(p), exist_ok=True)
        s3.download_file(sub["bucket"], k, p + ".part")
        os.replace(p + ".part", p)

    with ThreadPoolExecutor(16) as ex:
        list(ex.map(one, keys))
    json.dump(sub, open(os.path.join(dest, "_submission.json"), "w"), indent=1, default=str)
    return sub["name"], len(keys)


if __name__ == "__main__":
    exp_dir, out_dir = sys.argv[1], sys.argv[2]
    subs = submissions(exp_dir)
    print(f"{len(subs)} mini-SWE-agent submissions", flush=True)
    for s in subs:
        try:
            print(*fetch(s, out_dir), flush=True)
        except Exception as e:  # keep going; log failures
            print("FAILED", s["name"], repr(e), flush=True)
