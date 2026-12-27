# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "can we make it exper folder 13-finn-baseline"
# Runs finn/run.sh with the settings of config.yaml.
#   uv run --locked --extra cpu python experiments/13-finn-baseline/run.py experiments/13-finn-baseline/config.yaml setup
#   uv run --locked --extra cpu python experiments/13-finn-baseline/run.py experiments/13-finn-baseline/config.yaml build
#   ... config.yaml build debug        only the given stages (debug: one-frame RTL vs netlist stream comparison)
import os
import subprocess
import sys

import yaml

cfg = yaml.safe_load(open(sys.argv[1]))
env = dict(os.environ, FINN_BUILD_ROOT=os.path.abspath(cfg["build_root"]), FINN_RESULTS_ROOT=os.path.abspath(cfg["results_root"]),
           NUM_DEFAULT_WORKERS=str(cfg["workers"]), FINN_XILINX_PATH=os.path.expanduser(cfg["xilinx_path"]),
           LICENSE_MAC=cfg["license_mac"], **({"FINN_DOCKER_TAG": cfg["docker_tag"]} if cfg.get("docker_tag") else {}))
if sys.argv[2] == "setup":
    commands = [[step] for step in cfg["setup"]]
else:
    commands = [[stage, name] for name in cfg["configs"] for stage in sys.argv[3:] or cfg["stages"]]
for command in commands:
    print("==", " ".join(command), flush=True)
    subprocess.run(["bash", cfg["finn"], *command], env=env, check=True)
