#!/usr/bin/env python3
"""Optional low-memory Vivado run of the rtl_v2 accelerator. Standard library only; the main flow stays rtl_v2/run.py.

  lowmem.py check                     memory, swap, disk and Vivado; starts nothing
  lowmem.py size   [--period 4.0]     synthesis only: resources, before placement
  lowmem.py synth  [--period 4.0]     synthesis if still missing, then placement and routing
  lowmem.py report [--period 4.0]     prints and rewrites the results of finished runs
  lowmem.py package                   dist/rtl_v2_lowmem.tar.gz for the Vivado machine

Each stage is a separate Vivado process that ends with a checkpoint. A repeated command continues after the last finished stage;
--restart discards the checkpoints of that period. Builds, logs and memory records: build/rtl_v2_lowmem/. Results: results/rtl_v2_lowmem/."""

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "rtl_v2"))
import generate
import run as main_flow

BUILD, RESULTS = ROOT / "build/rtl_v2_lowmem", ROOT / "results/rtl_v2_lowmem"
GENERATED = BUILD / "generated"
STAGES = ("synth", "opt", "place", "route")
REPORTS = ("timing_summary.rpt", "critical_paths.rpt", "utilization.rpt", "utilization_hierarchy.rpt")
LABELS = {"size": "RESOURCE ESTIMATE ONLY: post-synthesis, not placed or routed. Its timing is not an implementation result.",
          "full": "Post-route implementation, out of context."}
GIB = 1 << 30
SAMPLE_S, PRINT_S = 5, 60
STOP_BELOW = 0.5 * GIB  # RAM plus swap; below this the kernel would soon end processes by itself


def memory():
    """Available RAM, free swap and total RAM in bytes, within the container limit if there is one."""
    info = {k: int(v.split()[0]) * 1024 for k, v in (line.split(":") for line in Path("/proc/meminfo").read_text().splitlines())}
    available, total = info["MemAvailable"], info["MemTotal"]
    group = Path("/sys/fs/cgroup")
    try:
        limit = int((group / "memory.max").read_text())  # "max" without a limit
        cache = int(re.search(r"^inactive_file (\d+)", (group / "memory.stat").read_text(), re.MULTILINE)[1])
        available, total = min(available, limit - int((group / "memory.current").read_text()) + cache), min(total, limit)
    except (OSError, ValueError, TypeError):
        pass
    return available, info["SwapFree"], total


def processes():
    """{pid: (parent, name, resident bytes)}"""
    out, page = {}, os.sysconf("SC_PAGE_SIZE")
    for path in Path("/proc").glob("[0-9]*/stat"):
        try:
            head, tail = path.read_text(errors="replace").rsplit(")", 1)
        except OSError:
            continue  # ended meanwhile
        fields = tail.split()
        out[int(path.parent.name)] = (int(fields[1]), head.split("(", 1)[1], int(fields[21]) * page)
    return out


def family(pid):
    table, members = processes(), {pid}
    while more := {p for p, (parent, _, _) in table.items() if parent in members} - members:
        members |= more
    return {p: table[p][2] for p in members if p in table}


def stop(process):
    """Ends the given run and its children, and nothing else."""
    for sign in (signal.SIGTERM, signal.SIGKILL):
        members = family(process.pid)
        for pid in members:
            try:
                os.kill(pid, sign)
            except ProcessLookupError:
                pass
        for _ in range(20):
            if process.poll() is not None and not any(Path(f"/proc/{pid}").exists() for pid in members):
                return
            time.sleep(0.5)


class Monitor(threading.Thread):
    """Records memory every few seconds and stops the run before RAM and swap are used up."""

    def __init__(self, process, stage, path):
        super().__init__(daemon=True)
        self.process, self.stage, self.path = process, stage, path
        self.done, self.exhausted, self.peak = threading.Event(), False, 0
        self.start_time = time.monotonic()

    def run(self):
        low, printed = 0, -PRINT_S
        new = not self.path.exists()
        with self.path.open("a", newline="") as handle:
            writer = csv.writer(handle)
            if new:
                writer.writerow(["stage", "elapsed_s", "vivado_rss_gib", "ram_available_gib", "swap_free_gib"])
            while not self.done.is_set():
                elapsed, used = time.monotonic() - self.start_time, sum(family(self.process.pid).values())
                available, swap, _ = memory()
                self.peak = max(self.peak, used)
                writer.writerow([self.stage, round(elapsed), *(f"{v / GIB:.2f}" for v in (used, available, swap))])
                handle.flush()
                if elapsed - printed >= PRINT_S:
                    printed = elapsed
                    print(f"[memory] {self.stage} {elapsed / 60:.0f} min: Vivado {used / GIB:.1f} GiB, RAM available {available / GIB:.1f}, swap free {swap / GIB:.1f}", flush=True)
                low = low + 1 if available + swap < STOP_BELOW else 0
                if low >= 3:
                    self.exhausted = True
                    print("[memory] RAM and swap are nearly used up: stopping this stage", flush=True)
                    stop(self.process)
                    return
                self.done.wait(SAMPLE_S)


def vivado(work, stage, arguments):
    """Runs one stage with its output on the terminal and in <stage>.log."""
    log = work / f"{stage}.log"
    command = ["vivado", "-mode", "batch", "-nojournal", "-log", work / f"{stage}.vivado.log", "-source", HERE / "stage.tcl", "-tclargs", *arguments]
    print(f"=== {stage}: started {time.strftime('%H:%M:%S')}, log {log}", flush=True)
    process = subprocess.Popen([*map(str, command)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", bufsize=1, cwd=work, start_new_session=True)
    monitor = Monitor(process, stage, work / "memory.csv")
    monitor.start()
    try:
        with log.open("w") as handle:
            for line in process.stdout:
                print(line, end="", flush=True)
                handle.write(line)
                handle.flush()
        code = process.wait()
    finally:
        monitor.done.set()
        if process.poll() is None:
            stop(process)
        monitor.join()
    minutes = (time.monotonic() - monitor.start_time) / 60
    if monitor.exhausted or code in (-9, 137):
        sys.exit(f"STOPPED: {stage} ran out of memory (peak {monitor.peak / GIB:.1f} GiB). Finished stages are kept; repeat the command with --threads 1 or on a larger machine.")
    if code:
        errors = [line for line in log.read_text(errors="replace").splitlines() if re.match("ERROR|FATAL|CRITICAL WARNING", line)]
        sys.exit("\n".join([f"FAILED: {stage}, see {log}", *errors[:8]]))
    print(f"=== {stage}: finished in {minutes:.1f} min, peak {monitor.peak / GIB:.1f} GiB", flush=True)


def check():
    available, swap, total = memory()
    BUILD.mkdir(parents=True, exist_ok=True)
    print(f"RAM {total / GIB:.1f} GiB, available {available / GIB:.1f}; swap free {swap / GIB:.1f}; disk free {shutil.disk_usage(BUILD).free / GIB:.0f} GiB; {os.cpu_count()} CPUs")
    others = [pid for pid, (_, name, _) in processes().items() if name == "vivado"]
    if others:
        print(f"another Vivado is running (process {', '.join(map(str, others))}); let it finish or close it first")
    if available + swap < 12 * GIB:
        print("warning: less than 12 GiB of RAM and swap together; close other programs first")
    main_flow.check_vivado()
    return not others


def sources():
    return [GENERATED / p.name if p.parent == main_flow.GENERATED else p for p in main_flow.sources()]


def implement(period, stage, threads, restart):
    if not check():
        sys.exit("not started")
    work = BUILD / f"{period:g}ns"
    if restart:
        shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    generate.write_system(generate.Accelerator(), GENERATED)
    digest = hashlib.sha256()
    for path in (*sources(), HERE / "stage.tcl"):
        digest.update(path.name.encode() + b"\0" + path.read_bytes())
    identity = work / "sources.sha256"
    if identity.exists() and identity.read_text() != digest.hexdigest():
        sys.exit("the sources changed since these checkpoints were made; repeat with --restart")
    identity.write_text(digest.hexdigest())
    for name in STAGES[:1] if stage == "size" else STAGES:
        if (work / f"post_{name}.dcp").is_file():
            print(f"=== {name}: checkpoint exists, skipped", flush=True)
        else:
            vivado(work, name, [work, f"{period:g}", name, threads, *(sources() if name == "synth" else [])])
        if name == "synth":
            publish(period, "size")
    if stage == "full":
        publish(period, "full")


def publish(period, stage):
    """Copies the reports without host, command lines and local paths, and writes labelled results."""
    source = BUILD / f"{period:g}ns/reports_{stage}"
    target = RESULTS / (f"{period:g}ns" + ("_size" if stage == "size" else ""))
    target.mkdir(parents=True, exist_ok=True)
    for name in REPORTS:
        lines = (source / name).read_text(errors="replace").splitlines()
        kept = [line.replace(str(ROOT) + "/", "") for line in lines if not re.match(r"\|\s*(Host|Command)\s*:", line)]
        (target / name).write_text("\n".join([f"# {LABELS[stage]}", *kept]) + "\n")
    facts = dict(line.split(maxsplit=1) for line in (source / "facts.txt").read_text().splitlines())
    used = main_flow.used_resources((source / "utilization.rpt").read_text())
    print(f"\n{LABELS[stage]}")
    for name, (available, limit) in main_flow.CHIP.items():
        share = 100 * used[name] / available
        print(f"{name:15} {used[name]:9g} of {available} = {share:5.1f}% (limit {limit}%){'' if share <= limit else '  OVER THE LIMIT'}")
    rows, columns, lanes = generate.plans.PLANS[generate.PLAN]["array"][:3]
    if used["DSPs"] != rows * columns * lanes // 4:
        print(f"warning: {rows * columns * lanes // 4} DSPs expected")
    wns, whs = float(facts["wns_ns"]), float(facts["whs_ns"])
    out = {"evidence": LABELS[stage], "vivado": facts["vivado"], "part": facts["part"], "period_ns": period,
           "utilization": {n: {"used": used[n], "available": a, "percent": round(100 * used[n] / a, 2)} for n, (a, _) in main_flow.CHIP.items()}}
    if stage == "size":
        out["pre_placement_wns_ns"] = wns
        print(f"setup slack before placement {wns:+.3f} ns at {period:g} ns (rough guide only)")
    else:
        met = wns >= 0 and whs >= 0 and facts["routing_errors"] == "0"
        out |= {"wns_ns": wns, "whs_ns": whs, "routing_errors": facts["routing_errors"], "timing_met": met}
        print(f"setup slack {wns:+.3f} ns, hold slack {whs:+.3f} ns, routing errors {facts['routing_errors']}: {'timing met' if met else 'NOT a valid result'}")
        if wns < 0:
            print(f"repeat with --period {period - wns + 0.1:.1f}")
    (target / "results.json").write_text(json.dumps(out, indent=2) + "\n")
    print(f"wrote {target}", flush=True)


def report(period):
    found = [s for s, name in (("size", "synth"), ("full", "route")) if (BUILD / f"{period:g}ns/post_{name}.dcp").is_file()]
    if not found:
        sys.exit("no finished run at this period")
    for stage in found:
        publish(period, stage)


def package():
    archive = ROOT / "dist/rtl_v2_lowmem.tar.gz"
    archive.parent.mkdir(exist_ok=True)
    units = [p.relative_to(ROOT) for p in sources() if main_flow.UNITS in p.parents]

    def clean(info):
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        return None if "__pycache__" in info.name else info

    with tarfile.open(archive, "w:gz") as tar:
        for part in (HERE.relative_to(ROOT), "rtl_v2", "experiments/synthesis/shared/plans.py", *units):
            tar.add(ROOT / part, f"rtl_v2_lowmem_package/{part}", filter=clean)
    archive.with_name(archive.name + ".sha256").write_text(f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n")
    print(f"wrote {archive}, {archive.stat().st_size / 1e3:.0f} kB")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["check", "size", "synth", "report", "package"])
    parser.add_argument("--period", type=float, default=4.0, help="clock period in ns")
    parser.add_argument("--threads", type=int, choices=range(1, 9), default=2, help="Vivado threads; fewer may need less memory")
    parser.add_argument("--restart", action="store_true", help="discard the checkpoints of this period")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit("terminated"))
    if args.command in ("size", "synth"):
        implement(args.period, "size" if args.command == "size" else "full", args.threads, args.restart)
    elif args.command == "report":
        report(args.period)
    elif args.command == "check":
        check()
    else:
        package()


if __name__ == "__main__":
    main()
