"""Stimulus of the synthesis experiments: worst-case coverage and agreement with the exported golden sums."""

import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments/synthesis"))
import vectors


def dot(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_worst_case_reaches_every_guard_bit_limit():
    """Both weight signs of both rows must meet full and zero activations of both columns, so every borrow occurs."""
    seen = set()
    for weights, acts, _ in vectors.made_up_tiles("extreme", 2, 2, 9, 4, 4, 36, random.Random(1)):
        seen.add(tuple(dot(weights[r][0], acts[0][c][0]) for r in range(2) for c in range(2)))
    assert {abs(v) for fields in seen for v in fields} == {0, 945}
    assert {(945, 945, -945, -945), (-945, -945, 945, 945), (-945, 0, -945, 0), (0, -945, 0, -945)} <= seen


@pytest.mark.parametrize("lanes", [9, 27])
def test_conv2_tiles_match_exported_sums(lanes):
    for weights, acts, golden in vectors.conv2_tiles(4, 2, lanes, 4, 3):
        sums = [[[sum(map(dot, weights[r], acts[s][c])) for c in range(2)] for s in range(4)] for r in range(4)]
        assert sums == golden
