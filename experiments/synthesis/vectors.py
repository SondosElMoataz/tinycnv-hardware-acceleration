#!/usr/bin/env python3
"""Stimulus and expected sums for tb_array_slice. Standard library only.

  random   random W4 weights (-7..7) and A4 activations
  extreme  tiles of constant +-7 weights and activations 0 or 15: every 11-bit field reaches +-945
  conv2    Conv2 of the trained W4A4 network on CIFAR-10 test image 0. The first tiles are also compared with the golden
           sums exported by model/export_hw.py, so the vectors do not rely on this file's own arithmetic.

A tile computes PAGE = SLOTS / 2 x COLS pixels for ROWS channels; tiles alternate between the two halves of the slots."""

import argparse
import random
from pathlib import Path

ARTIFACTS = Path(__file__).resolve().parents[2] / "artifacts/seed42-v1/hw"


def hexadecimal(codes):
    """Pack 4-bit codes, first code in the low bits."""
    return "".join(f"{c & 15:x}" for c in reversed(codes))


def words(name):
    return [int(w, 16) for w in (ARTIFACTS / name).read_text().split()]


def conv2_tiles(rows, cols, lanes, page, count):
    """Weights [row][step][lane], activations [slot][col][step][lane] and golden sums of consecutive Conv2 tiles."""
    if lanes % 9:
        raise SystemExit("conv2 vectors need whole 3 x 3 kernels: LANES must be a multiple of 9")
    signed = [w - 16 if w > 7 else w for w in words("conv2_weights.mem")]  # M, C, 3, 3
    image = words("0_outputs.hex")[:16 * 16 * 16]  # pooled Conv1: C, H, W
    golden = [v >> 4 for v in words("0_expected.hex")[16384:16384 + 32 * 256]]  # {signed 32-bit sum, 4-bit code}
    golden = [v - (1 << 32) if v >> 31 else v for v in golden]
    group, steps = lanes // 9, -(-16 // (lanes // 9))

    def pixel(c, y, x):
        return image[(c * 16 + y) * 16 + x] if c < 16 and 0 <= y < 16 and 0 <= x < 16 else 0

    for t in range(count):
        block = t % (256 // (page * cols))
        spots = [[divmod((block * page + s) * cols + c, 16) for c in range(cols)] for s in range(page)]
        weights = [[[signed[((r % 32) * 16 + k * group + l // 9) * 9 + l % 9] if k * group + l // 9 < 16 else 0 for l in range(lanes)]
                    for k in range(steps)] for r in range(rows)]
        acts = [[[[pixel(k * group + l // 9, y + l % 9 // 3 - 1, x + l % 3 - 1) for l in range(lanes)] for k in range(steps)]
                 for y, x in row] for row in spots]
        yield weights, acts, [[[golden[((r % 32) * 16 + y) * 16 + x] for y, x in row] for row in spots] for r in range(rows)]


def made_up_tiles(kind, rows, cols, lanes, page, steps, count, rng):
    for t in range(count):
        if kind == "random":
            w = lambda r: rng.randint(-7, 7)
            a = lambda c: rng.randint(0, 15)
        else:  # signs per row and activations per column cover every sign and borrow combination
            w = lambda r, t=t: (7, -7, 0)[(t // 3 ** (r % 2)) % 3]
            a = lambda c, t=t: 15 * (t // 9 >> (c % 2) & 1)
        yield ([[[w(r) for _ in range(lanes)] for _ in range(steps)] for r in range(rows)],
               [[[[a(c) for _ in range(lanes)] for _ in range(steps)] for c in range(cols)] for _ in range(page)], None)


def write(out, kind, rows, cols, lanes, slots, drains, tiles, seed=1):
    page, share = slots // 2, cols // drains
    steps = max(4, -(-share // 1)) if kind != "conv2" else -(-16 // (lanes // 9))  # enough cycles to read the last tile
    source = (conv2_tiles(rows, cols, lanes, page, tiles) if kind == "conv2"
              else made_up_tiles(kind, rows, cols, lanes, page, steps, tiles, random.Random(seed)))
    if steps < share:
        raise SystemExit(f"a tile of {steps} steps is shorter than its drain of {share} columns: raise DRAINS")
    stimulus, expected = [f"{tiles} {steps * page}"], []
    for t, (weights, acts, golden) in enumerate(source):
        for k in range(steps):
            row_codes = hexadecimal([code for r in range(rows) for code in weights[r][k]])
            stimulus += [f"{int(k == 0)} {(t % 2) * page + s:x} {row_codes} {hexadecimal([a for c in range(cols) for a in acts[s][c][k]])}"
                         for s in range(page)]
        sums = [[[sum(w * a for k in range(steps) for w, a in zip(weights[r][k], acts[s][c][k], strict=True)) for c in range(cols)]
                 for s in range(page)] for r in range(rows)]
        if golden is not None and golden != sums:
            raise SystemExit("the Conv2 vectors disagree with the exported golden sums")
        for s in range(page):
            for c in range(share):
                word = 0
                for r in range(rows):
                    for d in range(drains):
                        word |= (sums[r][s][d * share + c] & 0x3FFFF) << 18 * (r * drains + d)
                expected.append(f"{word:0{-(-rows * drains * 18 // 4)}x}")
    out.mkdir(parents=True, exist_ok=True)
    (out / "stimulus.txt").write_text("\n".join(stimulus) + "\n")
    (out / "expected.txt").write_text("\n".join(expected) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("kind", choices=["random", "extreme", "conv2"])
    for name, value in (("rows", 2), ("cols", 2), ("lanes", 9), ("slots", 8), ("drains", 1), ("tiles", 36)):
        parser.add_argument(f"--{name}", type=int, default=value)
    a = parser.parse_args()
    write(a.out, a.kind, a.rows, a.cols, a.lanes, a.slots, a.drains, a.tiles)


if __name__ == "__main__":
    main()
