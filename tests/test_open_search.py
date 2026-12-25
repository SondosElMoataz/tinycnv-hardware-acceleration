"""Open-dataflow search: the scorer against verified runs, and rejection of mappings that hardware cannot build."""

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "timeloop/scripts"))
import explore
import fpga_model as fm
import open_search

LINE = "Utilization = 0.89 | pJ/Compute = 0.267 | L6[WIO] Q1 - L5[W] Q1 - L4[IO] Q2 M2 - L3[{bank}] C2 S3 Q4Y C2Y M4Y P8X - L2[{pe}] M8 R3X C8X - L1[W] Q1 - L0[I] Q1 "


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    monkeypatch.setattr(fm, "TILE_OVERHEAD", 6)
    monkeypatch.setattr(fm, "FLEXIBLE_ROWS", True)


def pinned_levels(path):
    """Levels of a finished pinned run in the form of open_search.parse. os has no bank level: its array loops sit at FeatureBuf."""
    levels, name = {}, ""
    for line in path.read_text().splitlines():
        if m := re.match(r"(\w+) \[", line):
            name = m[1]
            levels[name] = ("O" if "Outputs" in line else "", [])
        elif m := re.search(r"for (\w) in \[0:(\d+)\)(?: \(Spatial-([XY])\))?", line):
            levels[name][1].append((m[1], int(m[2]), m[3] or ""))
    outer = levels["WeightStore"][1] + levels["FeatureBuf"][1]
    bank = levels.get("AccBuf") or ("", [v for v in outer if v[2]])
    return {"feature": ("IO", [v for v in outer if not v[2]]), "bank": bank, "pe": levels["PsumRF"]}


@pytest.mark.parametrize("name", ["os16x8l36crs", "ws128x1l48crs", "is64x1l72crs", "rs24x8l24crs"])
def test_scorer_reproduces_verified_cycles(name):
    """The scorer sees only loops. On the pinned mappings it must give the cycles that the model and Timeloop agree on."""
    df = name[:2]
    design = next(d for d in json.loads((explore.OUT / "shortlist.json").read_text()) if d["name"] == name)
    cfg = explore.modelled(design["config"])
    for layer in ("conv1", "conv2", "conv3"):
        run = "conv1_rgb8" if layer == "conv1" else layer
        levels = pinned_levels(explore.OUT / f"searches/{name}/{df}/{run}/timeloop-mapper.map.txt")
        assert open_search.analyse(cfg, layer, levels)["cycles"] == fm.layer_perf(cfg, layer)["cycles"], layer


def test_unfinished_sums_need_a_store():
    """Temporal C and S loops above the PEs need banks; without them 18-bit sums would sit in 4-bit feature memory."""
    cfg = open_search.config([32, 8, 27])
    built = {(bank, pe): open_search.analyse(cfg, "conv3", open_search.parse(LINE.format(bank=bank, pe=pe))[0]) for bank in ("", "O") for pe in ("", "O")}
    assert built["", ""] is built["", "O"] is None
    assert built["O", ""]["sums"] == "banks" and built["O", ""]["stationary"] == "input"
    assert built["O", "O"]["pe_sum"] and not built["O", ""]["pe_sum"]


def test_every_array_shape_can_be_scored():
    """One column with sums in the PEs has no os mapping for FC layers; it is scored all the same."""
    cfg = open_search.config([128, 1, 48])
    line = "Utilization = 1.00 | pJ/Compute = 0.2 | L6[WIO] Q1 - L5[W] Q1 - L4[IO] Q8 P4 - L3[] M64Y P2Y - L2[O] C2 S3 R3X C16X - L1[W] Q1 - L0[I] Q1 "
    layer = {**open_search.analyse(cfg, "conv3", open_search.parse(line)[0]), "energy": 1.0}
    assert layer["sums"] == "PEs"
    assert open_search.network(cfg, dict.fromkeys(explore.CONVS, layer))["cycles"] > 3 * layer["cycles"]
