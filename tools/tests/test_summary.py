"""Minimal tests for the per-run sanity metrics."""

import numpy as np
import pytest

from pds_tools import summary


def _win(label, alarm, alarm_f, alarm_d, saturated, D_hat, R=None):
    n = len(label)
    return {
        "label": np.array(label), "alarm": np.array(alarm), "alarm_f": np.array(alarm_f),
        "alarm_d": np.array(alarm_d), "saturated": np.array(saturated),
        "D_hat": np.array(D_hat, dtype=float), "R": np.array(R if R is not None else [5] * n),
    }


def test_rates_and_alarm_attribution():
    w = _win(
        label=[1, 1, 0, 0, 0],
        alarm=[1, 0, 1, 1, 0],
        alarm_f=[1, 0, 1, 0, 0],
        alarm_d=[0, 0, 0, 1, 0],
        saturated=[0, 0, 0, 1, 0],
        D_hat=[2, 2, 2, np.nan, 1],
    )
    ref_D = np.array([2, 2, 3, 9, 1])
    m = summary.window_metrics(w, ref_D)
    assert m["tpr"] == pytest.approx(0.5)
    assert m["fpr"] == pytest.approx(2 / 3)  # 2 alarms over 3 benign windows
    assert m["alarms_f_only"] == 2  # windows 0 and 2
    assert m["alarms_d_only"] == 1
    assert m["alarms_both"] == 0
    assert m["sat_frac"] == pytest.approx(1 / 5)


def test_d_relative_error_skips_saturated_and_empty():
    w = _win([0, 0, 0, 0], [0] * 4, [0] * 4, [0] * 4, [0, 1, 0, 0], [3.0, np.nan, 0.0, 4.0])
    ref_D = np.array([2, 5, 0, 4])
    m = summary.window_metrics(w, ref_D)
    # only windows 0 (|3-2|/2 = 0.5) and 3 (0) count
    assert m["d_rel_err"] == pytest.approx(0.25)


def test_source_metrics():
    # records: (true_count, flagged, est)
    true = np.array([5, 1, 1, 2, 4])
    flagged = np.array([1, 1, 0, 0, 1])
    est = np.array([5, 4, 1, 2, 4])
    m = summary.source_metrics(true, flagged, est, theta_f=3)
    assert m["f_err_flagged"] == pytest.approx(1 / 3)       # 1 of 3 flagged is light
    assert m["f_err_nonheavy"] == pytest.approx(1 / 3)      # 1 of 3 non-heavy is flagged
    assert m["cms_overest"] == pytest.approx((0 + 3 + 0 + 0 + 0) / 5)
