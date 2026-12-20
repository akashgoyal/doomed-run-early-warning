"""Copy task images from Docker Hub into this repository's GitHub releases (runs in GitHub Actions).

    python3 scripts/release_task_images.py --shard 0 --of 8 [--limit N] [--log FILE]
    python3 scripts/release_task_images.py --report            # markdown status of all images

Needs `gh` logged in (GH_TOKEN) and GITHUB_REPOSITORY. Layout of a release: src/drw/github_images.py.
Images with a finished release are skipped; an unfinished one (no `complete` asset) is deleted and redone.
office/github_images.conf can set LIMIT=<n> (only the first n images; for a trial run).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from drw.github_images import PART, release_tag  # noqa: E402
from drw.registry_copy import RegistryEnd  # noqa: E402


def gh(*args, check=True, capture=True) -> subprocess.CompletedProcess:
    return subprocess.run(["gh", *args], capture_output=capture, text=True, check=check)


def images(limit: int | None) -> list[str]:
    imgs = [x.strip() for x in open(ROOT / "office" / "task_images.txt") if x.strip() and not x.startswith("#")]
    conf = ROOT / "office" / "github_images.conf"
    if limit is None and conf.exists():
        for ln in conf.read_text().splitlines():
            if ln.strip().startswith("LIMIT=") and ln.split("=", 1)[1].strip().isdigit():
                limit = int(ln.split("=", 1)[1].strip()) or None
    return imgs[:limit] if limit else imgs


def release_assets(tag: str) -> list[str] | None:
    r = gh("release", "view", tag, "--json", "assets", "-q", ".assets[].name", check=False)
    return r.stdout.split() if r.returncode == 0 else None


def publish(image: str, work: Path, log) -> str:
    tag = release_tag(image)
    have = release_assets(tag)
    if have is not None and "complete" in have:
        return "already there"
    if have is not None:
        gh("release", "delete", tag, "--cleanup-tag", "-y", check=False)
    d = work / tag
    d.mkdir(parents=True, exist_ok=True)
    src = RegistryEnd("registry-1.docker.io", push=False)
    body, ctype = src.get_manifest(image)
    man = json.loads(body)
    parts, total = {}, 0
    for b in [man["config"]] + man["layers"]:
        digest = b["digest"]
        hx = digest.split(":", 1)[1]
        for attempt in range(4):
            try:
                h, n, written, out = hashlib.sha256(), 0, 0, None
                with src.open_blob(image, digest) as r:
                    while chunk := r.read(1 << 20):
                        if out is None or written >= PART:
                            if out:
                                out.close()
                            out, written = open(d / f"{hx}.part{n:02d}", "wb"), 0
                            n += 1
                        h.update(chunk)
                        out.write(chunk)
                        written += len(chunk)
                if out:
                    out.close()
                if "sha256:" + h.hexdigest() != digest:
                    raise RuntimeError(f"blob {digest[:19]} failed its sha256 check")
                break
            except Exception:  # noqa: BLE001
                for f in d.glob(f"{hx}.part*"):
                    f.unlink()
                if attempt == 3:
                    raise
                time.sleep(10 * (attempt + 1))
        if n == 1:
            (d / f"{hx}.part00").rename(d / hx)
        parts[hx] = n
        total += int(b.get("size", 0))
    (d / "manifest.json").write_bytes(body)
    (d / "manifest.type").write_text(ctype)
    (d / "blobs.json").write_text(json.dumps(parts))
    files = sorted(str(f) for f in d.iterdir())
    notes = f"Task image `{image}` (linux/amd64), copied from Docker Hub for the office run. Layout: src/drw/github_images.py."
    for attempt in range(3):
        if release_assets(tag) is None:
            r = gh("release", "create", tag, "--title", image, "--notes", notes, "--prerelease", "--latest=false",
                   *files, check=False)
        else:
            r = gh("release", "upload", tag, "--clobber", *files, check=False)
        if r.returncode == 0:
            break
        log(f"  upload attempt {attempt + 1} failed: {(r.stderr or r.stdout).strip()[-200:]}")
        time.sleep(20)
    else:
        raise RuntimeError("upload failed")
    (d / "complete").write_text(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    gh("release", "upload", tag, "--clobber", str(d / "complete"))
    shutil.rmtree(d, ignore_errors=True)
    return f"uploaded {total / 1e9:.2f} GB in {len(files)} files"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shard", type=int, default=0)
    ap.add_argument("--of", type=int, default=1)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--log")
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args()
    imgs = images(a.limit)
    if a.report:
        done = [i for i in imgs if "complete" in (release_assets(release_tag(i)) or [])]
        print(f"# Task images on GitHub releases\n\n{len(done)} of {len(imgs)} complete "
              f"({time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}).\n")
        missing = [i for i in imgs if i not in done]
        if missing:
            print("Missing:\n" + "".join(f"- {i} ({release_tag(i)})\n" for i in missing))
        return
    mine = imgs[a.shard::a.of]
    logf = open(a.log, "a") if a.log else None

    def log(msg):
        line = time.strftime("%H:%M:%S ") + msg
        print(line, flush=True)
        if logf:
            logf.write(line + "\n")
            logf.flush()

    log(f"shard {a.shard}/{a.of}: {len(mine)} images; disk free {shutil.disk_usage('/').free / 1e9:.0f} GB")
    work = Path(os.environ.get("RUNNER_TEMP") or tempfile.gettempdir()) / "drw-images"
    failed = 0
    for k, img in enumerate(mine, 1):
        t = time.time()
        try:
            msg = publish(img, work, log)
        except Exception as e:  # noqa: BLE001
            msg, failed = f"FAILED {str(e)[:300]}", failed + 1
            shutil.rmtree(work / release_tag(img), ignore_errors=True)
        log(f"[{k}/{len(mine)}] {img}: {msg} ({time.time() - t:.0f} s)")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
