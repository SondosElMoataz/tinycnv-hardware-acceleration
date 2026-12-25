"""Unified exploration: rejection, shortlist logic, free mapping constraints and reuse of finished runs."""

import csv
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "timeloop/scripts"))
import explore
import fpga_model as fm
import run_m2


def test_screen_rejects_designs_above_the_device():
    """64 x 48 LUT-multiplier PEs with 9 lanes need several devices; the small array fits in every variant."""
    count, kept = explore.evaluate_group(("os", "lut", 64, 48, 9, "crs", "nibble"))
    assert count > 0 and len(kept) == 0
    count, kept = explore.evaluate_group(("os", "cascade", 16, 8, 9, "crs", "nibble"))
    assert count == len(kept) > 0


def test_cascade_changes_luts_only():
    cfg = {**fm.DEFAULTS, "rows": 32, "cols": 8, "lanes": 9, "lane_mode": "crs", "conv1": "nibble", "slots": 4, "wbits": 2048, "drain": "row2",
           "overlap": True, "mult": "cascade"}
    perfs = fm.evaluate(explore.modelled(cfg))["perfs"]
    packed, cascade = explore.resources({**cfg, "mult": "dsp4"}, perfs), explore.resources(cfg, perfs)
    assert cascade["lut"] - cascade["lut_pe_total"] == packed["lut"] - packed["lut_pe_total"]
    assert cascade["dsp"] == packed["dsp"] == 576 and cascade["lut"] < packed["lut"]


def test_pareto_and_portfolio():
    points = np.array([[1, 5], [2, 2], [3, 3], [5, 1], [2, 2]])
    assert explore.pareto_mask(points).tolist() == [True, True, False, True, False]
    # Design 0 is the safest; design 2 repairs the draws in which 0 loses; design 1 adds nothing.
    loss = np.array([[0.1, 0.1, 0.9], [0.1, 0.2, 0.9], [0.5, 0.6, 0.0]])
    assert explore.portfolio(loss)[0] == [0, 2]


def test_free_mapping_constraints():
    assert explore.best_parallelism((32, 8, 9), "conv2") == 1
    assert explore.best_parallelism((32, 2, 36), "conv1") == 0.75  # 3 channels x 9 kernel positions on 36 lanes
    assert explore.best_parallelism((5, 1, 1), "conv2") == 0.8
    assert "InputReg, type: parallelism" in explore.free_constraints("conv2", (8, 8, 1))
    assert "PsumRF, type: spatial" not in explore.free_constraints("conv2", (8, 8, 1))
    # One column: every array factor belongs on the rows and every lane factor on the lanes. Wider arrays stay free.
    single = explore.free_constraints("conv1", (128, 1, 48))
    assert "AccBuf, type: spatial, factors: N=1 B=1, permutation: C R S N B M P Q, split: 0}" in single
    assert "PsumRF, type: spatial, factors: M=1 N=1 P=1 Q=1 B=1, permutation: C R S N B M P Q, split: 8}" in single
    assert "split" not in explore.free_constraints("conv1", (16, 8, 36))


def test_bound_is_below_every_design():
    for shape in ((32, 8, 9), (16, 8, 36), (32, 8, 27)):
        cfg = {**fm.DEFAULTS, **dict(zip(("rows", "cols", "lanes"), shape, strict=True)), "lane_mode": "crs", "conv1": "nibble", "slots": 8, "wbits": 4096,
               "drain": "row4", "overlap": True, "mult": "dsp4"}
        assert explore.mapping_bound(np.prod(shape).item(), 4096) <= fm.evaluate(cfg)["cycles"]


def test_reuse_needs_identical_inputs(tmp_path, monkeypatch):
    """A finished run of an earlier study is copied for the same input contents, whatever their path, and not otherwise."""
    root, out = tmp_path / "timeloop", tmp_path / "results/explore"
    (root / "a").mkdir(parents=True)
    out.mkdir(parents=True)
    for name, text in (("same", "x"), ("changed", "y")):
        (root / "a" / name).write_text(text)
    tasks = [{"experiment": "pinned", "config": n, "dataflow": "os", "layer": "conv2", "model_version": "2", "inputs": f"a/{n}", "output": f"searches/{n}"}
             for n in ("same", "changed")]
    with (out / "runs.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(tasks[0]))
        writer.writeheader()
        writer.writerows(tasks)
    monkeypatch.setattr(run_m2, "ROOT", root)
    monkeypatch.setattr(explore, "OUT", out)
    old = tmp_path / "results/m2/searches/old"
    old.mkdir(parents=True)
    (old / "done.json").write_text(json.dumps({"inputs_sha256": run_m2.digest(tasks[0])}))
    explore.reuse_finished()
    assert [run_m2.finished(t) for t in tasks] == [True, False]


def test_rows_of_ws_and_is_supply_four_products_per_dsp():
    """A DSP needs two channels and two pixels: 32 rows hold 16 x 2 of Conv3 for ws, and 2 channels x 16 pixels for is."""
    assert fm.shared_rows("ws", 32, "dsp4", "conv3") == {"M": 16, "P": 2}
    split = fm.shared_rows("is", 32, "dsp4", "conv3")
    assert split["M"] % 2 == 0 and split["P"] * split["Q"] % 2 == 0 and np.prod(list(split.values())) == 32
    # 24 rows: 8 channels x 3 pixel rows need 2 x 11 steps on Conv1, all 16 channels x 1 need 32.
    assert fm.shared_rows("ws", 24, "lut", "conv1") == {"M": 8, "P": 3}


def test_input_stationary_channels_on_rows_keep_the_work():
    """Unrolling channels trades pixels for channels: same cycles, and never fewer cycles than the multipliers allow."""
    base = {**fm.DEFAULTS, "dataflow": "is", "rows": 32, "cols": 4, "lanes": 9, "lane_mode": "crs", "conv1": "nibble", "slots": 1, "wbits": 4096,
            "drain": "row4", "overlap": True}
    pixels, both = (fm.layer_perf({**base, "mult": mult}, "conv3") for mult in ("lut", "dsp4"))
    assert pixels["compute_cycles"] == both["compute_cycles"] == fm.macs("conv3") / (32 * 4 * 9)


def test_every_dataflow_can_use_every_packing():
    for dataflow, mults in {"os": ("dsp4", "cascade"), "ws": ("dsp2", "dsp4", "cascade2", "cascade"), "is": ("dsp2", "dsp4", "cascade2", "cascade"),
                            "rs": ("dsp4", "cascade")}.items():
        for mult in mults:
            count, kept = explore.evaluate_group((dataflow, mult, 24 if dataflow == "rs" else 32, 4, 9, "crs", "nibble"))
            assert count == len(kept) > 0, (dataflow, mult)


def test_row_stationary_pays_for_kernel_taps_only_when_it_sweeps_them():
    """With 12 lanes the kernel row is unrolled (one weight and one pixel per lane, like ws); with 2 lanes it is swept."""
    base = {**fm.DEFAULTS, "dataflow": "rs", "rows": 24, "cols": 8, "lane_mode": "crs", "conv1": "nibble", "slots": 1, "wbits": 4096,
            "drain": "row2", "overlap": True, "mult": "cascade"}
    for lanes, saved in ((12, 12 * (36 - 12) + 18), (2, 0)):
        cfg = {**base, "lanes": lanes}
        perfs = fm.evaluate(explore.modelled(cfg))["perfs"]
        before = fm.resources(explore.modelled(cfg), perfs)["ff"]
        assert before - explore.resources(cfg, perfs)["ff"] == 24 * 8 * saved


def test_first_design_of_every_dataflow_gets_a_free_search():
    """Two designs in general, and always the best one of each dataflow, whatever its place."""
    flows = ["os", "os", "ws", "ws", "is"]
    assert [explore.searched_freely(flows, n) for n in range(5)] == [True, True, True, False, True]


def test_free_inputs_do_not_depend_on_the_pinned_mapping(monkeypatch):
    """A change of the pinned ws mapping, here its feature words per cycle, must not invalidate finished free searches."""
    cfg = {**fm.DEFAULTS, "rows": 16, "cols": 8, "lanes": 36, "lane_mode": "crs", "conv1": "nibble", "slots": 8, "wbits": 4096, "drain": "row4",
           "overlap": True, "mult": "dsp4"}
    before, chain_perf = explore.free_arch(cfg), fm.chain_perf
    monkeypatch.setattr(fm, "chain_perf", lambda c, n: {**chain_perf(c, n), "unshared_rate": 7})
    assert explore.free_arch(cfg) == before


def test_extra_designs_are_the_best_variant_of_the_named_array():
    """Designs named in explore.toml join the Timeloop runs once; a wrong name stops the screen."""
    os_, rs = (explore.SPACE["dataflow"].index(d) for d in ("os", "rs"))
    x = {"df": np.array([os_, rs, rs, rs]), "rows": np.array([32, 48, 48, 24]), "cols": np.array([8, 8, 8, 8]), "lanes": np.array([27, 12, 12, 24])}
    k, value = np.array([0, 1, 2, 3]), np.array([1.0, 5.0, 4.0, 3.0])
    assert explore.extra_designs(["rs 48x8x12", "os 32x8x27"], x, k, value, chosen=[0]) == [2]
    with pytest.raises(SystemExit, match="rs 5x5x5"):
        explore.extra_designs(["rs 5x5x5"], x, k, value, chosen=[])
