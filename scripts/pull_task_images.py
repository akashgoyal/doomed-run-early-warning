"""Pull the experiment's task images that are not loaded yet (online machines; offline ones use the bundle).

    uv run python scripts/pull_task_images.py [--tasks all|dev|test|a,b] [--workers 4]
    uv run python scripts/pull_task_images.py --check    # only ask the registry which images it has

The registry is IMAGE_MIRROR (DRW_IMAGE_MIRROR) if set, else Docker Hub.
Exit code 1 if any image could not be pulled (or, with --check, is missing).
"""
import argparse
import concurrent.futures as cf
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))
from run_experiment import load_tasks, have_image  # noqa: E402
from drw import sandbox  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", default="all")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--check", action="store_true", help="only check that the registry serves every image")
    a = ap.parse_args()
    t = load_tasks(str(ROOT / "data"))
    if a.tasks in ("dev", "test"):
        from analyze import split_of
        ids = [i for i in t.index if split_of(i) == a.tasks]
    elif a.tasks == "all":
        ids = list(t.index)
    else:
        ids = a.tasks.split(",")
    imgs = sorted({t.loc[i, "docker_image"] for i in ids})
    if a.check:
        import os
        from drw.registry_pull import check_manifest
        reg = os.environ.get("DRW_IMAGE_MIRROR", "").strip() or "registry-1.docker.io"
        with cf.ThreadPoolExecutor(8) as ex:
            res = list(ex.map(lambda i: (i, *check_manifest(reg, i)), imgs))
        bad = [(i, c, n) for i, c, n in res if c != 200]
        print(f"{reg}: {len(imgs) - len(bad)} of {len(imgs)} task images available")
        for i, c, n in bad:
            print(f"  missing {i} -> {c or 'no connection'} {n[:60]}")
        sys.exit(1 if bad else 0)
    missing = [i for i in imgs if not have_image(i)]
    print(f"{len(imgs)} task images, {len(imgs) - len(missing)} already loaded, pulling {len(missing)}", flush=True)

    def pull(img):
        for _ in range(3):
            if sandbox.pull_image(img)[0]:
                return img, True
        return img, False

    failed = []
    # udocker: one pull at a time (images share layers, and two pulls writing one layer can collide)
    with cf.ThreadPoolExecutor(a.workers if sandbox.backend() == "docker" else 1) as ex:
        for k, (img, ok) in enumerate(ex.map(pull, missing), 1):
            print(f"[{k}/{len(missing)}] {'ok' if ok else 'FAILED'} {img}", flush=True)
            if not ok:
                failed.append(img)
    if failed:
        sys.exit(f"{len(failed)} image(s) failed to pull, e.g. {failed[0]}")


if __name__ == "__main__":
    main()
