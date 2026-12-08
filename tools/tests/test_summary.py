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


def test_attack_window_metrics_and_alarm_attribution_split():
    w = _win(
        label=[1, 1, 1, 0, 0, 0],
        alarm=[1, 1, 0, 1, 1, 0],
        alarm_f=[1, 0, 0, 1, 0, 0],
        alarm_d=[0, 1, 0, 0, 1, 0],
        saturated=[1, 0, 0, 0, 0, 1],
        D_hat=[np.nan, 4.0, 5.0, 2.0, 2.0, np.nan],
    )
    ref_D = np.array([9, 5, 5, 2, 2, 9])
    m = summary.window_metrics(w, ref_D)
    assert m["sat_frac_atk"] == pytest.approx(1 / 3)  # window 0 of the 3 attack windows
    assert m["d_rel_err_atk"] == pytest.approx(0.1)  # windows 1 (0.2) and 2 (0.0)
    assert (m["alarms_f_only_atk"], m["alarms_d_only_atk"], m["alarms_both_atk"]) == (1, 1, 0)
    assert (m["alarms_f_only_ben"], m["alarms_d_only_ben"], m["alarms_both_ben"]) == (1, 1, 0)
    # the all-windows counters keep their meaning
    assert (m["alarms_f_only"], m["alarms_d_only"]) == (2, 2)


def test_attack_metrics_nan_without_attack_windows():
    w = _win([0, 0], [0, 0], [0, 0], [0, 0], [0, 0], [1.0, 1.0])
    m = summary.window_metrics(w, np.array([1, 1]))
    assert np.isnan(m["sat_frac_atk"]) and np.isnan(m["d_rel_err_atk"])
    assert m["alarms_f_only_atk"] == 0


def test_source_metrics_split_by_attack_membership():
    true = np.array([1, 1, 1, 5, 1, 2])
    flagged = np.array([1, 1, 0, 1, 0, 1])
    est = np.array([3, 1, 1, 5, 1, 4])
    is_atk = np.array([1, 1, 1, 0, 0, 0], dtype=bool)
    m = summary.source_metrics(true, flagged, est, theta_f=3, is_attack_src=is_atk)
    assert m["f_err_flagged"] == pytest.approx(3 / 4)       # light: idx 0, 1, 5 of 4 flagged
    assert m["f_err_flagged_atk"] == pytest.approx(1.0)     # flagged attack: idx 0, 1, both light
    assert m["f_err_flagged_ben"] == pytest.approx(1 / 2)   # flagged benign: idx 3 (heavy), 5 (light)


def test_source_tallies_add_up_across_chunks():
    rng = np.random.default_rng(0)
    true = rng.integers(1, 6, 200)
    flagged = rng.integers(0, 2, 200)
    est = true + rng.integers(0, 3, 200)
    atk = rng.integers(0, 2, 200).astype(bool)
    whole = summary.source_metrics(true, flagged, est, 3, atk)
    t = summary.source_tally(true[:70], flagged[:70], est[:70], 3, atk[:70])
    t = summary.merge_tallies(t, summary.source_tally(true[70:], flagged[70:], est[70:], 3, atk[70:]))
    parts = summary.tally_metrics(t)
    for k, v in whole.items():
        assert parts[k] == pytest.approx(v, nan_ok=True), k


def test_attack_record_mask_matches_window_and_source():
    atk = np.array([(0, 10, 1), (0, 20, 2), (3, 10, 1)],
                   dtype=[("win", "<u4"), ("src", "<u4"), ("count", "<u4")])
    rec = np.zeros(5, dtype=[("win", "<u4"), ("src", "<u4")])
    rec["win"] = [0, 0, 3, 3, 1]
    rec["src"] = [20, 30, 10, 20, 10]
    assert summary.attack_record_mask(rec, atk).tolist() == [True, False, True, False, False]
    assert summary.attack_record_mask(rec, atk[:0]).tolist() == [False] * 5
