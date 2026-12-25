"""Accelerator tables: write-back addresses and threshold search agree with the integer model."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "rtl_v2"))
import generate
import plans


@pytest.fixture(scope="module")
def design():
    return generate.Accelerator()


@pytest.mark.parametrize("mode", range(4))
def test_every_result_is_written_where_the_next_layer_reads_it(design, mode):
    layer, target = design.layers[mode], design.layers[mode + 1]
    s, conv = target.strides, target.name.startswith("conv")
    pool = 2 if layer.name.startswith("conv") else 1
    expected = {}
    m, _, p, q, _ = plans.LAYERS[layer.name]
    for word in range(m // 4):
        for i in range(p // pool):
            for j in range(q // pool):
                at = (i + 1) * s["P"] + (j + 1) * s["Q"] + word * s["C"] if conv else (word * (p // pool) * (q // pool) + i * (p // pool) + j) * s["C"]
                expected[target.base + at] = {(4 * word + c, i, j) for c in range(4)}
    # A pooled value is formed at the last row of its 2 x 2 group; fully connected results are not pooled.
    written = {a: {(m, p // pool, q // pool) for m, p, q in spots} for a, spots in design.writes(mode).items()}
    assert written == expected


def test_threshold_search_equals_the_exported_rule():
    """Every exported channel, and the same channels with a negative slope, which the trained network does not contain."""
    words = generate.read_words("thresholds.hex")
    for at in range(0, len(words), 16):
        row = [v - (1 << 32) if v >> 31 else v for v in words[at:at + 15]]
        for negative in (0, 1):
            table, invert = generate.search_table(row, negative)
            sign = -1 if negative else 1
            for total in {sign * t + e for t in row for e in (-1, 0, 1)}:
                assert sum(total >= u for u in table) ^ 15 * invert == sum(sign * total >= t for t in row)
