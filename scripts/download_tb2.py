"""Download Terminal-Bench 2.0 leaderboard trials (harborframework/terminal-bench-2-leaderboard)
into data/raw_tb2, pinned to one dataset commit (data/tb2_commit.txt).

Only trajectory.json, result.json, verifier/reward.txt and metadata.yaml are fetched (the
asciinema recordings and tmux pane dumps are large and not needed).

Usage: uv run python scripts/download_tb2.py [submission-glob ...]   (default: Terminus2*)
"""
import os
import sys

from huggingface_hub import HfApi, snapshot_download

REPO = "harborframework/terminal-bench-2-leaderboard"
ROOT = os.path.join(os.path.dirname(__file__), "..", "data")
FILES = ["metadata.yaml", "*/result.json", "*/agent/trajectory.json", "*/verifier/reward.txt"]


def main(globs):
    pin = os.path.join(ROOT, "tb2_commit.txt")
    if os.path.exists(pin):
        rev = open(pin).read().strip()
    else:
        rev = HfApi().dataset_info(REPO).sha
        open(pin, "w").write(rev + "\n")
    pats = [f"submissions/terminal-bench/2.0/{g}/{f}" for g in globs for f in FILES]
    p = snapshot_download(REPO, repo_type="dataset", revision=rev, allow_patterns=pats,
                          local_dir=os.path.join(ROOT, "raw_tb2"), max_workers=16)
    print("revision", rev, "->", p)


if __name__ == "__main__":
    main(sys.argv[1:] or ["Terminus2__*", "terminus-2__*"])
