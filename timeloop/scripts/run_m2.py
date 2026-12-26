#!/usr/bin/env python3
"""Run the Milestone 2 Timeloop sweep listed in results/timeloop/m2/runs.csv.

  run_m2.py                      run everything that is not finished, then summarise
  run_m2.py --dry-run            list what would run
  run_m2.py --only 'E1 .*conv2'  regex on "<experiment> <config> <dataflow> <layer>"
  run_m2.py --study explore      the runs planned by explore.py, which normally calls this script

A run is finished when its directory holds done.json with the SHA-256 of its current inputs and model
version, so an interrupted sweep resumes and a changed input or model is rerun. Each run works in a temporary directory that
replaces the output only on success: a failure or timeout never leaves partial results. Every attempt is
appended to status.csv, and failures keep their log in failed/. Timeloop is found on PATH, in
$TIMELOOP_BUILD, or in ~/timeloop-dev/timeloop/build. Standard library only.
"""

import argparse
import csv
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT.parent / "results/timeloop/m2"
stop = threading.Event()
lock = threading.Lock()
children = set()


def find_build():
    found = shutil.which("timeloop-mapper")
    options = [os.environ.get("TIMELOOP_BUILD"), Path(found).resolve().parent if found else None,
               Path.home() / "timeloop-dev/timeloop/build"]
    for build in filter(None, options):
        if (Path(build) / "timeloop-mapper").is_file():
            return Path(build)
    sys.exit("Timeloop not found: put it on PATH or set TIMELOOP_BUILD to its build directory")


def input_paths(task):
    return [ROOT / p for p in task["inputs"].split(";")]


def digest(task):
    """Hash of the model version and input contents, or None if an input is missing."""
    h = hashlib.sha256(task["model_version"].encode())
    for path in input_paths(task):
        if not path.is_file():
            return None
        h.update(path.read_bytes())
    return h.hexdigest()


def finished(task):
    marker = OUT / task["output"] / "done.json"
    return marker.is_file() and json.loads(marker.read_text())["inputs_sha256"] == digest(task)


def label(task):
    return " ".join(task[k] for k in ("experiment", "config", "dataflow", "layer"))


def record(task, status, seconds):
    path = OUT / "status.csv"
    with lock:
        new = not path.exists()
        with path.open("a", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            if new:
                writer.writerow(["finished_at", "experiment", "config", "dataflow", "layer", "status", "seconds"])
            writer.writerow([time.strftime("%Y-%m-%dT%H:%M:%S"),
                             *(task[k] for k in ("experiment", "config", "dataflow", "layer")), status, round(seconds)])


def execute(task, build, timeout):
    if stop.is_set():
        return "skipped"
    sha = digest(task)
    if sha is None:
        record(task, "missing-input", 0)
        return "missing-input"
    final = OUT / task["output"]
    work = final.with_name(final.name + ".tmp")
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    env = {**os.environ, "LD_LIBRARY_PATH": f"{build}:{build.parent / 'lib'}:{os.environ.get('LD_LIBRARY_PATH', '')}"}
    start = time.monotonic()
    log = work / "timeloop-mapper.log"
    with log.open("w") as handle:
        child = subprocess.Popen([str(build / "timeloop-mapper"), *(str(p) for p in input_paths(task))], cwd=work, env=env,
                                 stdout=handle, stderr=subprocess.STDOUT, start_new_session=True)
        with lock:
            children.add(child)
        try:
            code = child.wait(timeout)
            status = "done" if code == 0 else f"failed({code})"
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGKILL)
            child.wait()
            status = "timeout"
        with lock:
            children.discard(child)
    seconds = time.monotonic() - start
    if stop.is_set():
        shutil.rmtree(work, ignore_errors=True)
        return "interrupted"
    stats = work / "timeloop-mapper.stats.txt"
    if status == "done" and not (stats.is_file() and "\nCycles: " in stats.read_text()):
        status = "no-mapping"  # Timeloop exits with 0 when no valid mapping was found
    if status == "done":
        for extra in (*work.glob("*.xml"), *work.glob("*.oaves.csv"), *work.glob("*.tenssella.txt")):
            extra.unlink()
        log.write_text(log.read_text().replace(f"{ROOT.parent}/", ""))  # retained logs name repository paths only
        (work / "done.json").write_text(json.dumps({"inputs_sha256": sha, "seconds": round(seconds)}) + "\n")
        shutil.rmtree(final, ignore_errors=True)
        work.rename(final)
    else:
        failed = OUT / "failed" / f"{label(task).replace(' ', '-')}.log"
        failed.parent.mkdir(exist_ok=True)
        shutil.copy(log, failed)
        shutil.rmtree(work)
    record(task, status, seconds)
    return status


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2), help="parallel searches")
    parser.add_argument("--timeout", type=int, default=3600, help="seconds per run")
    parser.add_argument("--only", default=".", help="regex on '<experiment> <config> <dataflow> <layer>'")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-summary", action="store_true")
    parser.add_argument("--study", choices=["m2", "explore"], default="m2")
    args = parser.parse_args()
    OUT = OUT.with_name(args.study)
    with (OUT / "runs.csv").open() as handle:
        tasks = [t for t in csv.DictReader(handle) if re.search(args.only, label(t))]
    todo = [t for t in tasks if not finished(t)]
    print(f"{len(tasks)} runs selected, {len(tasks) - len(todo)} already finished, {len(todo)} to run", flush=True)
    if args.dry_run:
        print("\n".join(label(t) for t in todo))
        return
    guard = (OUT / ".lock").open("w")
    try:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("another run_m2.py is already running")
    build = find_build()

    def interrupt(*_):
        stop.set()
        for child in list(children):
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    signal.signal(signal.SIGINT, interrupt)
    signal.signal(signal.SIGTERM, interrupt)
    tally, count, start = {}, 0, time.monotonic()
    with ThreadPoolExecutor(args.jobs) as pool:
        futures = {pool.submit(execute, t, build, args.timeout): t for t in todo}
        for future, task in futures.items():
            status = future.result()
            count += 1
            tally[status] = tally.get(status, 0) + 1
            if status not in ("skipped", "interrupted"):
                print(f"[{count}/{len(todo)}, {(time.monotonic() - start) / 60:.0f} min] {status:8} {label(task)}",
                      flush=True)
    print(f"finished: {tally or 'nothing to do'}", flush=True)
    if stop.is_set():
        sys.exit("interrupted; run the same command to resume")
    if not args.no_summary:
        summary = {"m2": ["summarize_dse.py", "--plots"], "explore": ["explore.py", "report"]}[args.study]
        subprocess.run([sys.executable, str(ROOT / "scripts" / summary[0]), summary[1]], check=False)
    if any(s != "done" for s in tally):
        sys.exit("some runs did not complete: see status.csv and failed/; run the same command to retry them")


if __name__ == "__main__":
    main()
