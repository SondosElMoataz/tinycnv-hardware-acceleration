# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "create demo folder that read the dataset CIFAR-10 and output foreach
# image a class in text file; it can be run using rtl-v2 or expr-12 let's call it the same name in paper (ours-layer-reused,
# ours-pipeline); run rtl only and then test bench files against the actual classes; then output accuracy"
# Follow-ups: "I want this demo to be very easy it can be two seperate scripts just when I call python -m run_pipeline or
# run_reuse forexample it runs it"; "remove yaml it doens't need to have yaml"
"""ours-pipeline (experiments/12-pipeline-rtl) on CIFAR-10 test images in Verilator: a class per image, then the accuracy.

    uv run --locked --extra cpu python -m demo.run_pipeline                  # first 1000 test images
    uv run --locked --extra cpu python -m demo.run_pipeline --images 10000   # all
"""

import sys

from demo.common import ROOT, call, run, verilator


def words(image):
    """CHW bytes, one per line."""
    return [f"{v:02x}\n" for v in image.flatten().tolist()]


def build(work):
    """Experiment 12's generated weights and thresholds, then the bench."""
    exp, generated, units = ROOT / "experiments/12-pipeline-rtl", ROOT / "build/exp12/pipeline", ROOT / "experiments/synthesis/rtl"
    call([sys.executable, exp / "run.py", exp / "config.yaml", "pipeline_generate"], work / "generate.log")
    sources = [generated / "net_pkg.sv", exp / "rtl/wired_layer.sv", generated / "wired_tops.sv",
               *(units / f"{n}.sv" for n in ("sum_tree", "accumulator", "skew", "pe_group")),
               exp / "rtl/pipeline.sv", exp / "rtl/pipeline_top.sv"]
    call([*verilator("-j", 8), "--top-module", "tb_pipeline", "--Mdir", work / "sim", *sources, ROOT / "demo/tb/tb_pipeline.sv"],
         work / "compile.log")
    return work / "sim/Vtb_pipeline", [], words


def main():
    run("ours-pipeline", build)


if __name__ == "__main__":
    main()
