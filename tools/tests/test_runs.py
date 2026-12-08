"""Tests for the experiment matrix builder, argument derivation and validation."""

import json

import numpy as np
import pytest

from pds_tools import runs


def test_t_tag_matches_directory_names():
    assert runs.t_tag(1) == "1"
    assert runs.t_tag(1.0) == "1"
    assert runs.t_tag(0.5) == "0.5"
    assert runs.t_tag(2) == "2"


def test_full_matrix_size_and_exact_once_per_scenario_T():
    m = runs.build_matrix()
    sketch = [r for r in m if r.structure != "exact"]
    exact = [r for r in m if r.structure == "exact"]
    assert len(sketch) == 2 * 3 * 2 * 5 * 10 == 600
    assert len(exact) == 6
    assert {(r.scenario, r.T) for r in exact} == {
        (s, t) for s in ("E0", "E2") for t in ("1", "0.5", "2")
    }
    assert len(set(m)) == len(m)  # no duplicates


def test_exact_run_has_no_budget_or_seed_dependence():
    (e,) = [r for r in runs.build_matrix(["E0"], [1], ["cbf"], [1024], [0, 1]) if r.structure == "exact"]
    assert (e.budget, e.seed) == (0, 0)
    assert e.stem == "exact"
    assert e.group == "E0_T1"


def test_sketch_stem_and_group():
    r = runs.Run("E2", "0.5", "cms", 4096, 7)
    assert r.stem == "cms_B4096_s7"
    assert r.group == "E2_T0.5"


def test_matrix_without_exact_and_subset():
    m = runs.build_matrix(["E2"], [1], ["cbf", "cms"], [1024, 2048], [0, 1, 2], with_exact=False)
    assert len(m) == 1 * 1 * 2 * 2 * 3
    assert all(r.scenario == "E2" for r in m)


def test_output_paths(tmp_path):
    r = runs.Run("E2", "1", "cbf", 4096, 3)
    csv, binf, js = runs.output_paths(tmp_path, r)
    assert csv == tmp_path / "E2_T1" / "cbf_B4096_s3.csv"
    assert binf.suffix == ".bin" and js.suffix == ".json"


def _write_fixture(tmp_path):
    data = tmp_path / "data"
    cal = data / "calibration"
    sc = data / "scenarios" / "E2_T0.5"
    cal.mkdir(parents=True)
    sc.mkdir(parents=True)
    (cal / "T0.5.json").write_text(
        json.dumps({"theta_R": 5, "theta_f": 3, "theta_D": 7, "f_max": 20})
    )
    (sc / "meta.json").write_text(
        json.dumps({"T_us": 500000, "eval_interval_us": [1000, 9000]})
    )
    return data


def test_load_params_reads_meta_and_calibration(tmp_path):
    data = _write_fixture(tmp_path)
    p = runs.load_params(data, "E2", "0.5")
    assert p.events == data / "scenarios" / "E2_T0.5" / "events.bin"
    assert (p.eval_start, p.eval_end, p.T_us) == (1000, 9000, 500000)
    assert (p.theta_R, p.theta_f, p.theta_D, p.f_max) == (5, 3, 7, 20)


def test_runner_args_for_sketch_run(tmp_path):
    data = _write_fixture(tmp_path)
    p = runs.load_params(data, "E2", "0.5")
    r = runs.Run("E2", "0.5", "cbf", 2048, 9)
    a = runs.runner_args(r, p, "/bin/pds_run", "o.csv", "o.bin")
    d = dict(zip(a[1::2], a[2::2]))
    assert a[0] == "/bin/pds_run"
    assert d["--structure"] == "cbf"
    assert d["--budget"] == "2048"
    assert d["--seed"] == "9"
    assert d["--eval-start-us"] == "1000" and d["--eval-end-us"] == "9000"
    assert d["--T-us"] == "500000"
    assert (d["--theta-R"], d["--theta-f"], d["--theta-D"], d["--f-max"]) == ("5", "3", "7", "20")
    assert d["--out-windows"] == "o.csv" and d["--out-sources"] == "o.bin"
    assert d["--events"].endswith("E2_T0.5/events.bin")


def test_is_done_requires_all_outputs_and_pending_filters(tmp_path):
    r1 = runs.Run("E0", "1", "cbf", 1024, 0)
    r2 = runs.Run("E0", "1", "cbf", 1024, 1)
    csv, binf, js = runs.output_paths(tmp_path, r1)
    csv.parent.mkdir(parents=True)
    csv.write_text("x")
    binf.write_bytes(b"")
    assert not runs.is_done(tmp_path, r1)  # json (completion marker) missing
    js.write_text("{}")
    assert runs.is_done(tmp_path, r1)
    assert runs.pending([r1, r2], tmp_path) == [r2]


def test_wrap_with_memory_cap_prefers_systemd_run():
    cmd = ["pds_run", "--x", "1"]
    w = runs.wrap_with_memory_cap(cmd, "1G", have_systemd=True)
    assert w[:3] == ["systemd-run", "--user", "--scope"]
    assert "MemoryMax=1G" in w and "MemorySwapMax=0" in w
    assert w[-3:] == cmd
    w2 = runs.wrap_with_memory_cap(cmd, "1G", have_systemd=False)
    assert w2[0] == "prlimit" and w2[-3:] == cmd


# ---- validation of the exact reference against windows.csv -------------------------


def _ref(R, D, Fmax):
    return {
        "R": np.array(R), "D": np.array(D), "Fmax": np.array(Fmax),
    }


def _exact(R, D_hat, alarm_f):
    return {
        "R": np.array(R), "D_hat": np.array(D_hat, dtype=float),
        "alarm_f": np.array(alarm_f), "saturated": np.zeros(len(R), dtype=int),
    }


def test_compare_exact_accepts_matching_run():
    ref = _ref([0, 4, 2], [0, 2, 2], [0, 3, 1])
    ex = _exact([0, 4, 2], [0, 2, 2], [0, 1, 0])
    assert runs.compare_exact(ref, ex, theta_f=3) == []


def test_compare_exact_reports_each_kind_of_mismatch():
    ref = _ref([0, 4, 2], [0, 2, 2], [0, 3, 1])
    ex = _exact([0, 5, 2], [0, 3, 2], [0, 0, 0])
    errs = runs.compare_exact(ref, ex, theta_f=3)
    joined = " ".join(errs)
    assert "R" in joined and "D" in joined and "alarm_f" in joined


def test_compare_exact_reports_length_mismatch():
    ref = _ref([0, 4], [0, 2], [0, 3])
    ex = _exact([0], [0], [0])
    assert any("windows" in e for e in runs.compare_exact(ref, ex, theta_f=3))


def test_scenario_window_lengths_default_per_scenario():
    assert runs.scenario_Ts("E0") == runs.T_VALUES
    assert runs.scenario_Ts("E4") == (1, 0.5, 2)
    for s in runs.SWEEP_SCENARIOS:
        assert runs.scenario_Ts(s) == (1,)


def test_sweep_scenario_names_and_rates():
    assert runs.SWEEP_SCENARIOS == ("E4r100", "E4r300", "E4r1000", "E4r3000", "E4r10000")
    assert runs.E4_SCENARIOS == ("E4",) + runs.SWEEP_SCENARIOS


def test_e4_matrix_uses_per_scenario_window_lengths():
    m = runs.build_matrix(runs.E4_SCENARIOS)
    groups = {r.group for r in m}
    assert groups == {"E4_T1", "E4_T0.5", "E4_T2", *(f"{s}_T1" for s in runs.SWEEP_SCENARIOS)}
    assert len([r for r in m if r.structure == "exact"]) == 8
    assert len([r for r in m if r.structure != "exact"]) == 8 * 100


def test_explicit_Ts_override_per_scenario_defaults():
    m = runs.build_matrix(["E4r100"], [0.5], ["cbf"], [1024], [0])
    assert {r.group for r in m} == {"E4r100_T0.5"}


def test_legacy_default_matrix_is_unchanged():
    assert runs.SCENARIOS == ("E0", "E2")
    assert {r.group for r in runs.build_matrix()} == {
        f"{s}_T{t}" for s in ("E0", "E2") for t in ("1", "0.5", "2")}
