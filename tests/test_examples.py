"""Run drw-waste on the sample inputs in examples/ and compare with the committed outputs in
examples/expected/. Run from the repository root:

    uv run python tests/test_examples.py            # check
    uv run python tests/test_examples.py --update   # regenerate examples/expected after a rule change
"""
import filecmp
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def run(out):
    subprocess.run([sys.executable, "-m", "drw.analyze", "examples", "--html", "--out", out], cwd=ROOT, check=True,
                   capture_output=True, env={**os.environ, "PYTHONPATH": os.path.join(ROOT, "src")})


def main(update=False):
    exp = os.path.join(ROOT, "examples", "expected")
    if update:
        shutil.rmtree(exp, ignore_errors=True)
        run(os.path.relpath(exp, ROOT))
        print("updated", exp)
        return 0
    with tempfile.TemporaryDirectory() as d:
        run(d)
        names = ["runs.csv", "steps.csv", "summary.json"] + [os.path.join("html", n) for n in sorted(os.listdir(os.path.join(exp, "html")))]
        bad = [n for n in names if not os.path.exists(os.path.join(d, n)) or not filecmp.cmp(os.path.join(d, n), os.path.join(exp, n), shallow=False)]
    print("all outputs match examples/expected" if not bad else f"differ from examples/expected: {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main("--update" in sys.argv))
