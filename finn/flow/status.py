"""Show how far each FINN build has progressed. Standard library only.

    python3 finn/flow/status.py [<build root>]
"""

import json
import sys
import time
from pathlib import Path

IMPLEMENTATION = ["post_synth.dcp", "post_place.dcp", "post_route.dcp", "timing.txt", "power.rpt"]


def age(path):
    minutes = (time.time() - path.stat().st_mtime) / 60
    return f"{minutes:.0f} min ago"


def describe(build):
    for stage in ("estimate", "hardware"):
        record = build / stage / "build.json"
        if not record.is_file():
            continue
        steps = json.loads(record.read_text())["steps"]
        done = [s for s in steps if (build / stage / "intermediate_models" / f"{s}.onnx").is_file()]
        remaining = [s for s in steps if s not in done]
        log = build / stage / "build_dataflow.log"
        line = f"{build.name}/{stage}: {len(done)}/{len(steps)} steps"
        if remaining:
            line += f", next or running: {remaining[0]}"
        if log.is_file():
            line += f", log updated {age(log)}"
        yield line
    for state in sorted((build / "logs").glob("*.state"), key=lambda p: p.stat().st_mtime):
        yield f"{build.name}: {state.stem} {state.read_text().strip()}"
    impl = build / "impl"
    if impl.is_dir():
        done = [name for name in IMPLEMENTATION if (impl / name).is_file()]
        yield f"{build.name}/impl: {', '.join(done) or 'synthesis running or not started'}"


def main():
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2] / "build/finn"
    builds = sorted(p for p in root.glob("*") if (p / "logs").is_dir() or (p / "impl").is_dir() or list(p.glob("*/build.json")))
    lines = [line for build in builds for line in describe(build)]
    print("\n".join(lines) or "No builds yet")


if __name__ == "__main__":
    main()
