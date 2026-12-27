# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "create demo folder that read the dataset CIFAR-10 and output foreach
# image a class in text file; it can be run using rtl-v2 or expr-12 let's call it the same name in paper (ours-layer-reused,
# ours-pipeline); run rtl only and then test bench files against the actual classes; then output accuracy"
# Follow-ups: "I want this demo to be very easy it can be two seperate scripts just when I call python -m run_pipeline or
# run_reuse forexample it runs it"; "remove yaml it doens't need to have yaml"
"""ours-layer-reused (rtl_v2/) on CIFAR-10 test images in Verilator: a class per image, then the accuracy.

    uv run --locked --extra cpu python -m demo.run_reuse                  # first 1000 test images
    uv run --locked --extra cpu python -m demo.run_reuse --images 10000   # all
"""

from demo.common import ROOT, call, run, verilator
from rtl_v2 import run as v2


def words(image):
    """512 words of two RGB pixels: pixel x of the pair, channel c at bits 8 * (3x + c)."""
    rgb = image.flatten().tolist()
    return [f"{sum(rgb[c * 1024 + at + x] << 8 * (3 * x + c) for x in range(2) for c in range(3)):012x}\n"
            for at in range(0, 1024, 2)]


def build(work):
    """RTL V2's generated packages and the trained network as config words, then the bench."""
    accelerator = v2.generate.Accelerator()
    v2.generate.write_system(accelerator, v2.GENERATED)
    v2.generate.write_vectors(accelerator, work / "network", 1)
    call([*verilator("--output-split", 8000, "--output-split-cfuncs", 800, "-j", 4), "--top-module", "tb_layer_reused",
          "--Mdir", work / "sim", *v2.sources(), ROOT / "demo/tb/tb_layer_reused.sv"], work / "compile.log")
    return work / "sim/Vtb_layer_reused", [f"+CONFIG={work / 'network/config.txt'}"], words


def main():
    run("ours-layer-reused", build)


if __name__ == "__main__":
    main()
