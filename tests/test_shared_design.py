"""Shared designs: the plans follow the mappings that the search selected, and one set of hardware tables covers all five layers."""

import math
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments/synthesis/shared"))
import plans


def factors(text):
    """'Q16 M2 P8' -> {'Q': 16, 'M': 2, 'P': 8}, equal dimensions multiplied."""
    out = {}
    for d, n in re.findall(r"([A-Z])(\d+)", text):
        out[d] = out.get(d, 1) * int(n)
    return out


@pytest.mark.parametrize("name", ["32x8x27_open", "48x8x12_open", "16x8x36_open"])
def test_plan_uses_the_selected_unrolling(name):
    """Space and time factors of the report, dimension by dimension. Two start-up columns are the only extra steps."""
    report = (ROOT / "results/timeloop/open/report.md").read_text()
    section = report.split(f"### {name.removesuffix('_open')}, ")[1].split("###")[0]
    for layer in ("conv1", "conv2", "conv3"):
        array, lanes, loops = re.search(rf"\| {layer} \|.*\| array (.*?) ; lanes (.*?) ; loops (.*?) \|", section).groups()
        spec = plans.PLANS[name][layer]
        space = {d: n for d, n in spec["cells"]}
        space = {"M": 1, spec["pair"]: 1} | space
        space["M"] *= 2
        space[spec["pair"]] *= 2
        assert {d: n for d, n in space.items() if n > 1} == factors(array)
        size = dict(zip("MCPQRS", (*plans.LAYERS[layer], plans.LAYERS[layer][4]), strict=True))
        assert {d: min(n, size[d]) for d, n in spec["lanes"]} == factors(lanes)
        time = {}
        for d, n in spec["loops"]:
            time[d] = time.get(d, 1) * n
        if "columns" in spec:
            time["Q"] -= spec["columns"]
        assert time == factors(loops)


@pytest.mark.parametrize("name", plans.PLANS)
def test_one_set_of_tables_covers_all_layers(name):
    d = plans.Design(name)
    assert d.port <= plans.WEIGHT_PORT
    assert all(writes <= steps for writes, steps in d.write_back().values())
    for layer in d.layers:
        m, _, p, q, _ = plans.LAYERS[layer.name]
        spots = [s for line in d.outputs(layer) for s in line if s]
        assert len(spots) == len(set(spots)) == m * p * q
        # A window is complete before the next one starts, and a tile is read before its slots are used again.
        assert len(layer.chunks) <= layer.hold
        assert layer.slots * d.share(layer) <= layer.tile_steps or math.prod(n for _, n, _ in layer.steps[:layer.spec["tile"]]) == 1
        # Every multiplier in use has one weight and one input per step, so useful products add up to the layer.
        useful = sum(isinstance(v, tuple) for row in layer.where for v in row)
        assert useful * 2 * (2 if layer.name.startswith("conv") else 1) * layer.compute >= math.prod(plans.LAYERS[layer.name][:4]) * plans.LAYERS[layer.name][4] ** 2


def test_layout_without_enough_banks_is_rejected(monkeypatch):
    """A window of 180 words cannot be read in 8 cycles from 20 banks."""
    monkeypatch.setitem(plans.PLANS, "small", {**plans.PLANS["32x8x27_open"], "banks": 20})
    with pytest.raises(SystemExit, match="no layout of 180 words"):
        plans.Design("small")
