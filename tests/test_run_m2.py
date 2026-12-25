"""Resume, change detection, timeout and failure handling of the sweep runner, with a stand-in for Timeloop."""

import csv
import subprocess
import sys
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[1] / "timeloop/scripts/run_m2.py"
FAKE = """#!/bin/sh
case "$(cat "$1")" in
  good*) printf 'x\\nCycles: 5\\n' > $(basename $0).stats.txt; echo map > timeloop-mapper.map.yaml ;;
  slow*) sleep 30 ;;
  empty*) exit 0 ;;
  *) exit 1 ;;
esac
"""


def test_runner(tmp_path):
    project, build = tmp_path / "project", tmp_path / "build"
    scripts, out = project / "timeloop/scripts", project / "results/timeloop/m2"
    for d in (scripts, out, build):
        d.mkdir(parents=True)
    (scripts / "run_m2.py").write_text(RUNNER.read_text())
    (build / "timeloop-mapper").write_text(FAKE)
    (build / "timeloop-mapper").chmod(0o755)
    rows = [["E1", kind, "os", "conv2", "2", f"{kind}.yaml", f"searches/{kind}"]
            for kind in ("good", "slow", "empty", "bad")]

    def write_runs():
        with (out / "runs.csv").open("w", newline="") as handle:
            csv.writer(handle).writerows([["experiment", "config", "dataflow", "layer", "model_version", "inputs", "output"], *rows])

    write_runs()
    for kind in ("good", "slow", "empty", "bad"):
        (project / f"timeloop/{kind}.yaml").write_text(kind)

    def run(*args):
        result = subprocess.run([sys.executable, scripts / "run_m2.py", "--no-summary", "--timeout", "2", "--jobs", "2", *args],
                                env={"TIMELOOP_BUILD": str(build), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True,
                                check=False)
        return result.returncode, result.stdout

    code, _ = run()
    status = {(r["config"], r["dataflow"]): r["status"] for r in csv.DictReader((out / "status.csv").open())}
    assert code != 0
    assert status == {("good", "os"): "done", ("slow", "os"): "timeout", ("empty", "os"): "no-mapping",
                      ("bad", "os"): "failed(1)"}
    assert not (out / "searches/slow").exists()
    assert (out / "failed/E1-bad-os-conv2.log").is_file()

    assert "1 already finished, 0 to run" in run("--only", " good ")[1]
    (project / "timeloop/good.yaml").write_text("good, changed")
    assert "0 already finished, 1 to run" in run("--only", " good ", "--dry-run")[1]

    (project / "timeloop/good.yaml").write_text("good")
    assert "1 already finished, 0 to run" in run("--only", " good ", "--dry-run")[1]
    rows[0][4] = "3"  # a newer model invalidates the run although its input files are unchanged
    write_runs()
    assert "0 already finished, 1 to run" in run("--only", " good ", "--dry-run")[1]
