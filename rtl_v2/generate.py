#!/usr/bin/env python3
"""Tables, wiring, memory contents and golden vectors of the accelerator. Standard library only.

  generate.py rtl <out_dir>                    plan_pkg.sv, routes.sv (from plans.py) and system_pkg.sv
  generate.py vectors <out_dir> [--images N]   config.txt, and per image pixels, sums, buffer contents and logits

The array runs the plan `16x8x36_fixed` of experiments/synthesis/shared/plans.py. This file adds what surrounds the array: threshold
memories, the pooling order and the addresses of the write-back."""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments/synthesis/shared"))
import plans

PLAN = "16x8x36_fixed"
WRITERS = 8  # words written per cycle
PHASES = 2   # cycles per pooled line
COLUMNS = 4  # pooled columns per line
CHANNELS = 4  # codes per word


class Accelerator(plans.Design):
    """The planned array with feature layouts that take eight words per cycle without a bank conflict."""

    def __init__(self):
        super().__init__(PLAN)
        assert self.chunks == 1 and all(l.hold == 1 and l.word == CHANNELS for l in self.layers), "the array reads one window per cycle"
        image = self.pixel_offsets()
        assert len({a % self.banks for a in image}) == len(image)

    def accepts(self, layer, strides):
        for phase in range(PHASES):
            if len({a % self.banks for a in self.word_offsets(layer.name, strides, phase)}) < WRITERS:
                return False
        return True

    @staticmethod
    def word_offsets(target, strides, phase):
        """Address of the eight words of a phase relative to the first word of the pooled line, for the layer that will read them."""
        if target == "fc2":
            return [w * strides["C"] for w in range(WRITERS)]
        out = []
        for w in range(WRITERS):
            q, word = w % COLUMNS, 2 * phase + w // COLUMNS
            out.append((word * 16 + q) * strides["C"] if target == "fc1" else q * strides["Q"] + word * strides["C"])
        return out

    @staticmethod
    def port_of(fc, phase, w, i):
        """Array port with code i of word w."""
        if fc:
            m = CHANNELS * w + i
            return (m // 2) * 2 * 2 + m % 2
        q, m = w % COLUMNS, CHANNELS * (2 * phase + w // COLUMNS) + i
        return ((m // 2) * COLUMNS + q) * 2 + m % 2

    def pixel_offsets(self):
        """Two pixels of a row, each with its low and high nibble plane."""
        s = self.layers[0].strides
        return [q * s["Q"] + b * s["B"] for q in range(2) for b in range(2)]

    def line_format(self):
        """Per mode: result lines, lines per channel group, number of the first threshold entry, bit of the line number that is the pixel row, column groups."""
        lines, group, entry, row_bit, columns, at = [], [], [], [], [], 0
        for layer in self.layers:
            out = list(self.outputs(layer))
            first = [min(v[0] for v in line if v) if any(line) else None for line in out]
            starts = sorted({m for m in first if m is not None})
            lines.append(len(out))
            group.append(len(out) // len(starts))
            entry.append(at)
            at += len(starts) if layer.name != "fc2" else 0
            groups = layer.size["Q"] // 8 if layer.name.startswith("conv") else 1
            columns.append(groups)
            row_bit.append(1 + groups.bit_length() - 1)
        return lines, group, entry, row_bit, columns

    def write_loops(self, mode):
        """(count, address step) of column group, pooled row and channel group for the results of a mode, innermost first, and the first address."""
        layer, target = self.layers[mode], self.layers[mode + 1]
        s, lines, group = target.strides, *self.line_format()[:2]
        channels = lines[mode] // group[mode]
        if target.name == "fc2":
            return [(1, 0), (1, 0), (channels, WRITERS * s["C"])], target.base
        rows, columns = layer.size["P"] // 2, layer.size["Q"] // 8
        if target.name == "fc1":
            return [(columns, COLUMNS * s["C"]), (rows, 4 * s["C"]), (channels, 4 * 16 * s["C"])], target.base
        return [(columns, COLUMNS * s["Q"]), (rows, s["P"]), (channels, 4 * s["C"])], target.base + s["P"] + s["Q"]

    def writes(self, mode):
        """{address: ((m, p, q) or None) * 4} as the hardware forms them; used to check the tables against the array's result order."""
        layer = self.layers[mode]
        (n0, d0), (n1, d1), (n2, d2) = self.write_loops(mode)[0]
        base, fc = self.write_loops(mode)[1], layer.name == "fc1"
        row_bit, out = self.line_format()[3][mode], {}
        pooled = [line for i, line in enumerate(self.outputs(layer)) if (i % 2 == 0 if fc else i % 2 and i >> row_bit & 1)]
        assert len(pooled) == n0 * n1 * n2
        for i, line in enumerate(pooled):
            corner = base + i % n0 * d0 + i // n0 % n1 * d1 + i // n0 // n1 * d2
            for phase in range(1 if fc else PHASES):
                for w, offset in enumerate(self.word_offsets(self.layers[mode + 1].name, self.layers[mode + 1].strides, phase)):
                    assert corner + offset not in out
                    out[corner + offset] = tuple(line[self.port_of(fc, phase, w, c)] for c in range(CHANNELS))
        return out

    def threshold_channels(self):
        """{(port, entry): (layer, channel)}"""
        _, group, entry, _, _ = self.line_format()
        out = {}
        for mode, layer in enumerate(self.layers[:4]):
            for i, line in enumerate(self.outputs(layer)):
                for port, spot in enumerate(line):
                    if spot:
                        key, value = (port, entry[mode] + i // group[mode]), (layer.name, spot[0])
                        assert out.setdefault(key, value) == value
        return out


def deltas(loops):
    out, inner = [], 0
    for n, step in loops:
        out.append(step - inner)
        inner += (n - 1) * step
    return out


def write_system(design, out):
    d = design
    plans.write_rtl(d, out)
    aw = max(1, (d.depth - 1).bit_length())
    lines, group, entry, row_bit, columns = d.line_format()
    log2 = [g.bit_length() - 1 for g in group]
    assert all(1 << s == g for s, g in zip(log2, group, strict=True))
    loops = [d.write_loops(m) for m in range(4)]
    split = lambda values: ([v // d.banks for v in values], [v % d.banks for v in values])
    step_high, step_low = split([v for l, _ in loops for v in deltas(l)])
    base_high, base_low = split([b for _, b in loops])
    off_high, off_low = split([v for m in range(4) for f in range(PHASES) for v in d.word_offsets(d.layers[m + 1].name, d.layers[m + 1].strides, f)])
    image = d.layers[0].strides
    pixel_high, pixel_low = split(d.pixel_offsets())
    pixel_step_high, pixel_step_low = split(deltas([(16, 2 * image["Q"]), (32, image["P"])]))
    first_high, first_low = split([d.layers[0].base + image["P"] + image["Q"]])
    text = ["// Generated by generate.py: thresholds, pooling order and write addresses. Tables per mode; addresses are high * BANKS + low.", "package system_pkg;"]
    for key, width, values in (
            ("LINES", 9, lines), ("ENTRY", 4, entry), ("GROUP_SHIFT", 4, log2), ("ROW_BIT", 2, row_bit), ("COLUMN_MASK", 2, [c - 1 for c in columns]),
            ("WB_BOUND", 5, [n - 1 for l, _ in loops for n, _ in l]), ("WB_STEP_HIGH", aw, step_high), ("WB_STEP_LOW", 6, step_low),
            ("WB_BASE_HIGH", aw, base_high), ("WB_BASE_LOW", 6, base_low), ("WB_OFF_HIGH", aw, off_high), ("WB_OFF_LOW", 6, off_low),
            ("PX_OFF_HIGH", aw, pixel_high), ("PX_OFF_LOW", 6, pixel_low), ("PX_STEP_HIGH", aw, pixel_step_high), ("PX_STEP_LOW", 6, pixel_step_low),
            ("PX_BASE_HIGH", aw, first_high), ("PX_BASE_LOW", 6, first_low)):
        text.append(f"    localparam logic [{len(values) * width - 1}:0] {key} = {plans.literal(values, width)};")
    text.append("endpackage")
    (out / "system_pkg.sv").write_text("\n".join(text) + "\n")


def search_table(thresholds, negative):
    """Ascending boundaries u and an invert flag with code = count(sum >= u) ^ (15 if invert): a reversed comparison becomes a complement."""
    table = [1 - t for t in reversed(thresholds)] if negative else list(thresholds)
    assert table == sorted(table) and all(-(1 << 17) <= t < 1 << 17 for t in table)
    return table, int(negative)


def read_words(name):
    return [int(w, 16) for w in (plans.ARTIFACTS / name).read_text().split()]


def threshold_tables():
    """{(layer, channel): (table, invert)}"""
    words, out, at = read_words("thresholds.hex"), {}, 0
    for name in plans.NAMES[:4]:
        for m in range(plans.LAYERS[name][0]):
            row = [v - (1 << 32) if v >> 31 else v for v in words[at:at + 16]]
            out[name, m], at = search_table(row[:15], row[15] & 1), at + 16
    return out


def write_vectors(design, out, images):
    out.mkdir(parents=True, exist_ok=True)
    tables, config = threshold_tables(), []
    for (port, entry), channel in sorted(design.threshold_channels().items()):
        table, invert = tables[channel]
        config += [f"1 {port << 8 | entry << 4 | k:x} {v & 0x3FFFF:x}" for k, v in enumerate([*table, invert])]
    for image in range(images):
        folder = out / str(image)
        plans.write_vectors(design, folder, image)
        load = [line.split() for line in (folder / "load.txt").read_text().splitlines()[1:]]
        if image == 0:
            config += [f"0 {int(block) << 7 | int(address, 16):x} {data}" for kind, block, address, data in load if kind == "1"]
        first = design.layers[1].base // design.banks  # the image itself is checked through the Conv1 sums
        buffer = [f"{bank} {address} {data}" for kind, bank, address, data in load if kind == "0" and int(address, 16) >= first]
        (folder / "buffer.txt").write_text(f"{len(buffer)}\n" + "\n".join(buffer) + "\n")
        (folder / "load.txt").unlink()
        rgb = read_words(f"{image}_pixels.hex")
        pairs = [sum(rgb[c * 1024 + at + x] << 8 * (3 * x + c) for x in range(2) for c in range(3)) for at in range(0, 1024, 2)]
        (folder / "pixels.txt").write_text("\n".join(f"{v:012x}" for v in pairs) + "\n")
        logits = plans.trained_network(image)["fc2"][2]
        (folder / "logits.txt").write_text(f"{sum((v & 0xFFFF) << 16 * i for i, v in enumerate(logits)):040x}\n")
    (out / "config.txt").write_text(f"{len(config)}\n" + "\n".join(config) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["rtl", "vectors"])
    parser.add_argument("out", type=Path)
    parser.add_argument("--images", type=int, default=16)
    args = parser.parse_args()
    design = Accelerator()
    if args.command == "rtl":
        write_system(design, args.out)
    else:
        write_vectors(design, args.out, args.images)


if __name__ == "__main__":
    main()
