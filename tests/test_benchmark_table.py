"""The comparison table: one definition of latency, throughput and energy for every platform."""

import json

import pytest

from analysis import benchmark_table as table


def test_batch1_uses_the_course_formulas():
    row = table.operating_point(power_w=2.0, latency_ms=0.5)
    assert row["fps"] == pytest.approx(2000)
    assert row["energy_mj"] == pytest.approx(1.0)
    assert row["gops_per_watt"] == pytest.approx(table.OPS / 1e-3 / 1e9)


def test_rtl_v2_keeps_the_three_times_apart():
    sim = json.loads((table.ROOT / "results/rtl_v2/simulation.json").read_text())
    first, last, interval = sim["first_pixel_to_logits_cycles"], sim["last_pixel_to_logits_cycles"], sim["interval_cycles"]
    assert first - last == 511  # 512 input words, one per cycle
    assert sim["compute_cycles"] < last < interval < first
    v2 = table.columns()["RTL V2"]
    assert v2["batch1"]["latency_ms"] == pytest.approx(first * 4e-6)
    assert v2["steady"]["fps"] == pytest.approx(1e9 / (interval * 4))


def test_retained_results_agree_with_the_table():
    v2, saved = table.columns()["RTL V2"], json.loads((table.ROOT / "results/rtl_v2/4ns/results.json").read_text())
    assert saved["batch1"] == pytest.approx(v2["batch1"])
    assert saved["steady_state"] == pytest.approx(v2["steady"])


def test_baseline_counts_the_pixel_loading():
    base = table.columns()["Baseline RTL"]
    assert base["batch1"]["latency_ms"] == pytest.approx((3072 + 1 + 80974) * 1e-5)
    assert base["last_pixel_ms"] < base["batch1"]["latency_ms"]


def test_published_table_is_current():
    assert (table.ROOT / "results/comparison.md").read_text() == table.render()
