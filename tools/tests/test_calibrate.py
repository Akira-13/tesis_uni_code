"""Tests for threshold calibration on exact per-window counts."""

import json

import numpy as np
import pytest

from pds_tools import calibrate as cal

S = 1_000_000


def arr(xs, dt="i8"):
    return np.array(xs, dtype=dt)


def test_calibrate_percentile_over_nonempty_windows_only():
    # 100 windows; only 4 are non-empty. Empty windows must not dilute percentiles.
    t = arr([0, 10 * S, 10 * S + 1, 20 * S, 20 * S + 1, 20 * S + 2, 30 * S])
    src = arr([1, 1, 2, 5, 5, 5, 9], "u4")
    c = cal.calibrate(t, src, start=0, end=100 * S, T_us=S)
    assert c["n_windows"] == 100
    assert c["n_nonempty"] == 4
    assert c["theta_R"] == 3  # R values [1,2,3,1], p99 higher -> 3
    assert c["theta_D"] == 2
    assert c["theta_f"] == 3
    assert c["f_max"] == 3
    assert c["percentile"] == 99 and c["percentile_method"] == "higher"
    assert c["interval_us"] == [0, 100 * S]
    assert c["T_us"] == S and c["T_s"] == 1.0


def test_calibrate_json_serialisable_and_integer_thresholds():
    t = arr([0, 1, 2])
    c = cal.calibrate(t, arr([1, 1, 2], "u4"), 0, S, S)
    s = json.dumps(c)
    back = json.loads(s)
    assert isinstance(back["theta_R"], int) and isinstance(back["theta_f"], int)


def test_calibrate_no_events_raises():
    with pytest.raises(ValueError):
        cal.calibrate(arr([]), arr([], "u4"), 0, S, S)


def test_saturation_points():
    sat = cal.saturation_points()
    # CBF: m = floor(8*B/5) counters, k hashes, (m/k) ln m ; CMS: w = B/16, w ln w
    m = (8 * 1024) // 5
    assert sat["CBF"][1024] == pytest.approx((m / 2) * np.log(m))
    w = 1024 // 16
    assert sat["CMS"][1024] == pytest.approx(w * np.log(w))
    assert cal.min_saturation() == pytest.approx(min(sat["CMS"][1024], sat["CBF"][1024]))


def test_checks_counter_width_warning_and_saturation_assert():
    t = arr([0, 1, 2])
    c = cal.calibrate(t, arr([1, 1, 1], "u4"), 0, S, S)
    assert c["checks"]["cbf_counter_ok"] is True
    assert c["warnings"] == []
    # force an over-wide counter
    t = arr(list(range(40)))
    c = cal.calibrate(t, arr([1] * 40, "u4"), 0, S, S)
    assert c["checks"]["cbf_counter_ok"] is False
    assert any("31" in x for x in c["warnings"])


def test_theta_d_saturation_assert():
    with pytest.raises(AssertionError):
        cal.check_theta_d(10_000)


def test_calibration_path_naming():
    assert str(cal.calibration_path("data/calibration", 1.0)).endswith("T1.json")
    assert str(cal.calibration_path("data/calibration", 0.5)).endswith("T0.5.json")
    assert str(cal.calibration_path("data/calibration", 2)).endswith("T2.json")
