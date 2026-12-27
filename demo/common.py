# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "create demo folder that read the dataset CIFAR-10 and output foreach
# image a class in text file; it can be run using rtl-v2 or expr-12 let's call it the same name in paper (ours-layer-reused,
# ours-pipeline); run rtl only and then test bench files against the actual classes; then output accuracy"
# Follow-ups: "add if __name__ == __main__ also I dont like losly code and constants"; "I want this demo to be very easy it
# can be two seperate scripts just when I call python -m run_pipeline or run_reuse forexample it runs it"; "remove yaml it
# doens't need to have yaml"
"""Steps shared by demo/run_pipeline.py and demo/run_reuse.py: CIFAR-10 test images, RTL chunks, class files, accuracy."""

import argparse
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import torch

from model.data import build_cifar10_datasets
from model.integer_reference import load_reference

ROOT = Path(__file__).resolve().parent.parent


def options(design):
    """Command-line options; every one has a default, so the script runs with none."""
    parser = argparse.ArgumentParser(description=f"{design}: CIFAR-10 test images through the RTL, then the accuracy")
    parser.add_argument("--images", type=int, default=1000, help="first N test images (10000 = all)")
    parser.add_argument("--chunk", type=int, default=250, help="images per simulation (at most 250)")
    parser.add_argument("--jobs", type=int, default=8, help="simulations at once")
    parser.add_argument("--data", type=Path, default=ROOT / "data", help="CIFAR-10 root")
    parser.add_argument("--build", type=Path, default=ROOT / "build/demo" / design)
    parser.add_argument("--output", type=Path, default=ROOT / "demo/output" / design, help="labels, predictions, accuracy")
    return parser.parse_args()


def verilator(*flags):
    """Verilator, with the same light optimization as the rtl_v2 and experiment 12 benches."""
    return ["verilator", "--binary", "--timing", "-Wno-fatal", "-Wno-WIDTH", "-Wno-UNOPTFLAT", "-Wno-TIMESCALEMOD",
            "-MAKEFLAGS", "OPT_FAST=-O1 OPT_SLOW=-O0 OPT_GLOBAL=-O1 VM_PCH=0", *flags]


def call(command, log):
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w") as handle:
        if subprocess.run([*map(str, command)], stdout=handle, stderr=subprocess.STDOUT, cwd=ROOT).returncode:
            sys.exit(f"FAILED: see {log}")


def load_test_set(args):
    """First `images` CIFAR-10 test images as uint8 CHW (as the hardware sees them), their classes and the class names."""
    _, checkpoint = load_reference()
    test = build_cifar10_datasets(args.data, config=checkpoint["data_config"], seed=checkpoint["training_config"]["seed"])["test"]
    pixels = [torch.round(test[i][0] * 255).to(torch.uint8) for i in range(args.images)]
    labels = [test[i][1] for i in range(args.images)]
    return pixels, labels, test.classes


def simulate(binary, extra, words, pixels, start, n, work):
    """One chunk of images through the bench; returns its (image, class) lines."""
    hexfile, classes = work / f"pixels_{start}.hex", work / f"classes_{start}.txt"
    hexfile.write_text("".join(w for image in pixels[start:start + n] for w in words(image)))
    call([binary, f"+PIXELS={hexfile}", f"+OUT={classes}", f"+IMAGES={n}", f"+FIRST={start}", *extra], work / f"sim_{start}.log")
    print(f"images {start}..{start + n - 1} done", flush=True)
    return [(int(i), int(c)) for i, c in (line.split() for line in classes.read_text().splitlines())]


def run_rtl(args, pixels, binary, extra, words):
    """All images through the bench, `jobs` chunks of `chunk` images at once."""
    count = len(pixels)
    with ThreadPoolExecutor(args.jobs) as pool:
        chunks = pool.map(lambda start: simulate(binary, extra, words, pixels, start, min(args.chunk, count - start), args.build),
                          range(0, count, args.chunk))
        return sorted(pair for lines in chunks for pair in lines)


def write_classes(path, pairs, names):
    path.write_text("".join(f"{i} {c} {names[c]}\n" for i, c in pairs))


def read_classes(path):
    return {int(i): int(c) for i, c, _ in (line.split() for line in path.read_text().splitlines())}


def accuracy(design, labels_file, predictions_file):
    """Testbench classes against the actual classes."""
    want, got = read_classes(labels_file), read_classes(predictions_file)
    correct = sum(got.get(i) == c for i, c in want.items())
    return (f"design {design}\nimages {len(want)}\nclassified {len(got)}\ncorrect {correct}\n"
            f"top-1 accuracy {100 * correct / len(want):.2f} %\n")


def run(design, build):
    """labels.txt, then `build(work)` -> (bench binary, extra plusargs, image -> hex lines), predictions.txt, accuracy.txt."""
    args = options(design)
    shutil.rmtree(args.build, ignore_errors=True)
    args.output.mkdir(parents=True, exist_ok=True)
    pixels, labels, names = load_test_set(args)
    write_classes(args.output / "labels.txt", enumerate(labels), names)
    binary, extra, words = build(args.build)
    write_classes(args.output / "predictions.txt", run_rtl(args, pixels, binary, extra, words), names)
    summary = accuracy(design, args.output / "labels.txt", args.output / "predictions.txt")
    (args.output / "accuracy.txt").write_text(summary)
    print(summary, end="")
