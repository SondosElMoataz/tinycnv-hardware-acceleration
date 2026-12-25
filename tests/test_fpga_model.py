"""Checks of the analytical FPGA design-space model against hand-calculated cases."""

import itertools
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "timeloop/scripts"))
import fpga_model as fm

OS = {"rows": 16, "cols": 8, "lanes": 9, "lane_mode": "crs", "slots": 2, "wbits": 2048, "drain": "row", "overlap": True, "conv1": "nibble"}
WS = {**OS, "dataflow": "ws", "slots": 1}
IS = {**OS, "dataflow": "is", "slots": 1}
RS = {**OS, "dataflow": "rs", "slots": 1, "rows": 12, "cols": 8, "lanes": 4, "lane_mode": "c"}


def test_input_stationary_conv2_by_hand():
    # 16 rows <- 4 x 4 pixels (16 tiles); 9 lanes hold the kernel; 8 columns <- C (2 steps of 32 output channels).
    p = fm.layer_perf(IS, "conv2")
    assert p["tiles"] == 16 and p["compute_cycles"] == 16 * 2 * 32
    # Each 6 x 6 pixel window (4 x 4 outputs, 3 x 3 kernel) of 8 channels is read once per 32 cycles.
    assert p["input_fetch"] == 16 * 2 * 36 * 8
    assert p["weight_fetch"] == 16 * 32 * 16 * 9  # re-read for each of the 16 tiles


def test_row_stationary_conv3_by_hand():
    # 3 of 12 rows <- kernel rows, 4 <- C; 4 lanes <- C (16 of 32 channels, 2 steps); 8 columns <- P.
    # The other placements of the free rows (M) and columns do the same work in the same time.
    p = fm.layer_perf(RS, "conv3")
    assert p["active_pes"] == 96
    assert p["compute_cycles"] == 1_179_648 / (96 * 4)
    # Every kernel is loaded once per pass over the P rows, all eight of which run in parallel.
    assert p["weight_fetch"] == 64 * 32 * 9


def test_weight_stationary_uses_spare_rows_for_pixels():
    wide = {**WS, "rows": 32}
    assert fm.layer_perf(wide, "conv1")["mapping"]["Y"] == {"M": 16, "P": 2}


@pytest.mark.parametrize(("dataflow", "mult"), [("is", "dsp2"), ("rs", "dsp4")])
def test_packing_around_shared_weights_halves_fc(dataflow, mult):
    base = {**OS, "dataflow": dataflow, "slots": 1, "rows": 12, "cols": 8, "lanes": 4, "lane_mode": "c"}
    lut, packed = (fm.layer_perf({**base, "mult": m}, "fc1")["compute_cycles"] for m in ("lut", mult))
    assert packed > 1.8 * lut


def test_output_stationary_cycles_of_the_first_screen_are_preserved():
    cycles = {n: fm.layer_perf(OS, n)["cycles"] for n in fm.LAYERS}
    assert cycles == {"conv1": 1168, "conv2": 1104, "conv3": 1072, "fc1": 135, "fc2": 11}


def test_active_pes_never_exceed_the_array():
    for cfg in (OS, WS, IS, RS):
        assert all(fm.layer_perf(cfg, n)["active_pes"] <= 128 for n in fm.LAYERS)
    assert fm.layer_perf(OS, "conv2")["active_pes"] == 128


def test_weight_stationary_conv2_by_hand():
    # 16 rows <- M (2 tiles); 9 lanes hold the 3x3 kernel; 8 columns <- C (2 of 16 steps); 256 pixels per step.
    p = fm.layer_perf(WS, "conv2")
    assert p["compute_cycles"] == 2 * 2 * 256
    assert p["weight_fetch"] == 32 * 16 * 9  # every weight is loaded once
    # The line buffer needs one row of 16 pixels and one more pixel before the first window of each tile.
    # Draining 16 x 256 outputs at 16 per cycle overlaps the 512-cycle tile; the last drain is appended.
    assert p["cycles"] == 2 * (512 + 17 + fm.TILE_OVERHEAD) + 256


def test_weight_stationary_line_buffer_reads_each_pixel_once_per_pass():
    # Conv2: 2 output tiles x 2 channel steps x 256 pixels x 8 channels, instead of 9 pixels per cycle.
    p = fm.layer_perf(WS, "conv2")
    assert p["input_fetch"] == 2 * 2 * 256 * 8 and p["delivered"] == 8
    assert p["line_ops"] == 2 * p["input_fetch"]  # two stored rows are read and shifted for every new pixel
    # Conv3 has the widest buffer as well: 2 rows x 8 channels x 4 bits, in 32-deep LUTRAM (14 bits per 8 LUTs).
    assert fm.evaluate(WS)["res"]["lutram_line"] == 5 * 8
    # Without parallel kernel positions there is no window to buffer.
    assert fm.layer_perf({**WS, "lanes": 4, "cols": 2, "lane_mode": "c"}, "conv2")["line_ops"] == 0


@pytest.mark.parametrize("base", [WS, IS, RS])
def test_partial_sum_access_cost_depends_on_the_bank_not_the_bank_count(base):
    def per_access(rows):
        cfg = {**base, "rows": rows}
        p = fm.layer_perf(cfg, "conv2")
        return fm.psum_energy(cfg, "conv2", p)["bank"] / p["acc_ops"]
    assert per_access(12) == pytest.approx(per_access(24))


def test_every_dataflow_pays_the_same_for_a_pe_update():
    for cfg in (OS, WS, IS, RS):
        cfg = {**cfg, "slots": 1}
        p = fm.layer_perf(cfg, "conv2")
        updates = 1_179_648 / p["lanes_used"]
        assert fm.psum_energy(cfg, "conv2", p)["pe"] == pytest.approx(2 * updates * fm.e_small(18, 1))


def test_wires_follow_the_axis_that_shares_the_word():
    # Weights are shared by columns (os, rs), go to one column (ws) or are shared by all rows (is).
    assert [fm.hops(c, "conv2")[0] for c in (OS, WS, RS, IS)] == [8, 8, 8, 16]
    assert fm.hops(IS, "fc1")[0] == 8


def test_only_output_stationary_results_cross_the_array():
    def result(cfg, cols):
        cfg = {**cfg, "cols": cols, "slots": 1}
        return fm.psum_energy(cfg, "conv2", fm.layer_perf(cfg, "conv2"))["result"]
    assert result(OS, 16) - result(OS, 8) == pytest.approx(8192 * 4 * 18 * fm.E_BIT_HOP)
    assert result(WS, 16) == pytest.approx(result(WS, 8))


def test_weight_stationary_fc1_is_bound_by_the_weight_port():
    p = fm.layer_perf({**WS, "wbits": 64}, "fc1")
    assert p["bound"] == "weights"
    assert p["cycles"] >= 65_536 * 4 / 64


def test_weight_loading_is_averaged_over_a_tile():
    # 4 tiles x 29 steps x (16 rows x 4 columns x 9 lanes) x 4 b / 2,048 b per cycle = 33 cycles per tile;
    # rounding every step up to 2 cycles would give 58.
    p = fm.layer_perf({**WS, "cols": 4, "drain": "row4"}, "fc1")
    assert p["cycles"] == 4 * (33 + fm.TILE_OVERHEAD) + 1


def test_packed_dsp_halves_the_neurons_available_to_fc_layers():
    small = {**OS, "rows": 8, "cols": 8, "mult": "lut"}
    full, packed = (fm.layer_perf({**small, "mult": m}, "fc1") for m in ("lut", "dsp4"))
    assert (full["active_pes"], packed["active_pes"]) == (64, 32)


def test_half_feature_bandwidth_doubles_the_most_demanding_layer():
    base, half = (fm.layer_perf({**OS, "fbw": f}, "conv2") for f in (1, 0.5))
    assert half["tiles"] * (2 * 32 + fm.TILE_OVERHEAD) <= half["cycles"]
    assert base["compute_cycles"] == half["compute_cycles"]


def test_multiplier_choice_moves_cost_from_luts_to_dsps():
    lut, one, four = (fm.evaluate({**OS, "mult": m})["res"] for m in ("lut", "dsp1", "dsp4"))
    assert (lut["dsp"], one["dsp"], four["dsp"]) == (0, 1152, 288)
    assert four["lut"] < lut["lut"] and one["lut"] < lut["lut"]


def test_lutram_weight_store_replaces_bram():
    bram, lutram = (fm.evaluate({**OS, "wstore": s})["res"] for s in ("bram", "lutram"))
    assert bram["weight_bram36"] == 29 and lutram["weight_bram36"] == 0
    assert lutram["lut"] - bram["lut"] >= 2048 * 3  # 176 words need three 64-deep LUTs per bit


def test_power_of_two_banking_rounds_each_window_side():
    exact, pow2 = (fm.evaluate({**OS, "banks": b})["res"]["feature_banks"] for b in ("exact", "pow2"))
    assert (exact, pow2) == (30, 64)  # window 3 x 10 -> 4 x 16


@pytest.mark.parametrize("shape", [(3, 10), (3, 6), (4, 16), (5, 7)])
def test_cyclic_banking_is_conflict_free(shape):
    a, b = shape
    for p, q in itertools.product(range(32), repeat=2):
        banks = {fm.bank_of(p + i, q + j, a, b) for i in range(a) for j in range(b)}
        assert len(banks) == a * b


def test_four_products_fit_one_dsp_exactly():
    """Two signed W4 codes x two unsigned A4 codes in one 27 x 18 signed multiplication."""
    for w0, w1 in itertools.product(range(-7, 8), repeat=2):
        for a0, a1 in itertools.product(range(16), repeat=2):
            assert fm.dsp_pack4(w0, w1, a0, a1) == (w0 * a0, w0 * a1, w1 * a0, w1 * a1)


def design(name, dataflow, cycles, energy, lut, dsp=0, util=0.9):
    return {"name": name, "dataflow": dataflow, "cycles": cycles, "energy": energy, "lut_pct": lut, "ff_pct": 5,
            "bram_pct": 5, "dsp_pct": dsp, "conv23_util": util}


def test_finalists_respect_targets_and_keep_a_second_dataflow():
    rows = [design("too_large", "os", 1000, 1, 50), design("idle", "os", 1100, 1, 20, util=0.5),
            design("fast", "os", 2000, 5, 30), design("lean", "os", 2500, 4, 10), design("dominated", "os", 2600, 6, 12),
            design("other", "rs", 3000, 3, 12), design("weak", "ws", 5000, 2, 30)]
    picks, front = fm.finalists(rows)
    assert picks == {"fast": "performance", "lean": "balanced", "other": "challenger"}
    assert {r["name"] for r in front} == {"fast", "lean", "other", "weak"}


def test_finalists_accept_a_small_or_empty_pool():
    assert fm.finalists([design("only", "os", 2000, 5, 30)])[0] == {"only": "performance"}
    assert fm.finalists([design("too_large", "os", 1000, 1, 50)]) == ({}, [])


def test_footprint_counts_dsps_like_luts():
    assert fm.footprint(design("dsp", "os", 1, 1, 10, dsp=23)) == 23


def test_shortlist_starts_with_the_fastest_shape_within_the_targets():
    row = lambda cycles: {"cycles": cycles, "energy": 1}
    target = ("cycles", "any", "nominal", 35)
    often = {k: row(3000) for k in [("cycles", "any", "nominal", b) for b in (12, 20, 25)]} | {target: row(3300)}
    picks, _, _ = fm.cover({"often": often, "fast": {target: row(2200)}}, 2)
    assert picks == ["fast", "often"]


def test_dsp_cascade_holds_nine_packed_products():
    """Nine W4 x A4 products per field can be summed before one unpack; ten can overflow an 11-bit field."""

    def cascade(count, w0, w1, a0, a1):
        total = count * (w0 + (w1 << 22)) * (a0 + (a1 << 11))
        fields = []
        for _ in range(4):
            field = ((total & 0x7FF) ^ 0x400) - 0x400
            fields.append(field)
            total = (total - field) >> 11
        return fields == [count * w * a for w in (w0, w1) for a in (a0, a1)]

    corners = list(itertools.product((-7, 0, 7), (-7, 0, 7), (0, 15), (0, 15)))
    assert all(cascade(9, *c) for c in corners)
    assert not all(cascade(10, *c) for c in corners)
