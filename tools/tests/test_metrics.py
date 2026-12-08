"""Per-run metrics (Day 4): detection, latency, attribution, F/D component error."""

import numpy as np
import pytest

from pds_tools import metrics

nan = float("nan")


def test_detection_counts_confusion_and_rates():
    label = [1, 1, 1, 0, 0, 0, 0]
    alarm = [1, 1, 0, 1, 0, 0, 0]
    m = metrics.detection_counts(label, alarm)
    assert (m["tp"], m["fn"], m["fp"], m["tn"]) == (2, 1, 1, 3)
    assert m["tpr"] == pytest.approx(2 / 3)
    assert m["fpr"] == pytest.approx(1 / 4)
    assert m["precision"] == pytest.approx(2 / 3)
    assert m["f1"] == pytest.approx(2 * (2 / 3) * (2 / 3) / (4 / 3))


def test_detection_undefined_values_are_nan():
    # No attack windows: TPR undefined; no alarms: precision and F1 undefined.
    m = metrics.detection_counts([0, 0, 0], [0, 0, 0])
    assert np.isnan(m["tpr"]) and np.isnan(m["precision"]) and np.isnan(m["f1"])
    assert m["fpr"] == 0.0
    # Attack windows but no alarm at all: precision undefined, F1 undefined, TPR = 0.
    m = metrics.detection_counts([1, 1, 0], [0, 0, 0])
    assert m["tpr"] == 0.0 and np.isnan(m["precision"]) and np.isnan(m["f1"])
    # Alarms but TP = 0 with attack present: precision 0, F1 0 (defined).
    m = metrics.detection_counts([1, 0], [0, 1])
    assert m["precision"] == 0.0 and m["f1"] == 0.0


def test_latency_is_end_of_first_alarm_window_from_t0():
    T = 1_000_000
    t_start = np.arange(6) * T + 1000
    t0 = t_start[2] + 400_000  # inside window 2
    # alarm before t0 is ignored; first alarm at/after window 2 is window 3.
    alarm = [1, 0, 0, 1, 1, 0]
    assert metrics.detection_latency(alarm, t_start, T, t0) == pytest.approx(
        (t_start[3] + T - t0) / 1e6)
    # Alarm in the window that contains t0 counts.
    alarm = [0, 0, 1, 0, 0, 0]
    assert metrics.detection_latency(alarm, t_start, T, t0) == pytest.approx(
        (t_start[2] + T - t0) / 1e6)


def test_latency_nan_without_attack_or_detection():
    t_start = np.arange(4) * 1_000_000
    assert np.isnan(metrics.detection_latency([1, 1, 1, 1], t_start, 1_000_000, None))
    assert np.isnan(metrics.detection_latency([1, 0, 0, 0], t_start, 1_000_000, 2_500_000))


def test_alarm_attribution_split_by_label():
    label = np.array([1, 1, 1, 0, 0, 0])
    alarm = np.array([1, 1, 1, 1, 1, 0])
    af = np.array([1, 0, 1, 1, 0, 0])
    ad = np.array([0, 1, 1, 0, 1, 0])
    m = metrics.alarm_attribution(label, alarm, af, ad)
    assert (m["alarms_f_only_atk"], m["alarms_d_only_atk"], m["alarms_both_atk"]) == (1, 1, 1)
    assert (m["alarms_f_only_ben"], m["alarms_d_only_ben"], m["alarms_both_ben"]) == (1, 1, 0)


def test_d_metrics_skip_saturated_and_empty_and_split():
    label = np.array([0, 0, 0, 1, 1, 1])
    sat = np.array([0, 1, 0, 0, 1, 0])
    D_hat = np.array([3.0, nan, 1.0, 12.0, nan, 5.0])
    D = np.array([2, 5, 0, 10, 10, 5])
    m = metrics.d_metrics(label, sat, D_hat, D)
    assert m["d_rel_err_ben"] == pytest.approx(0.5)  # only window 0 is usable
    assert m["d_n_ben"] == 1
    assert m["d_rel_err_atk"] == pytest.approx((0.2 + 0.0) / 2)
    assert m["d_rel_err_all"] == pytest.approx((0.5 + 0.2 + 0.0) / 3)
    assert m["sat_frac_ben"] == pytest.approx(1 / 3)
    assert m["sat_frac_atk"] == pytest.approx(1 / 3)
    assert m["sat_frac_all"] == pytest.approx(2 / 6)


def test_d_metrics_nan_when_group_empty():
    m = metrics.d_metrics(np.array([0, 0]), np.array([0, 0]), np.array([1.0, 2.0]), np.array([1, 2]))
    assert np.isnan(m["d_rel_err_atk"]) and np.isnan(m["sat_frac_atk"])
    assert m["d_rel_err_ben"] == 0.0


def test_percentile_from_hist_matches_inverted_cdf():
    rng = np.random.default_rng(1)
    x = rng.integers(0, 40, size=1001)
    h = np.bincount(x)
    for q in (0.5, 0.99, 1.0):
        assert metrics.percentile_from_hist(h, q) == np.percentile(x, 100 * q, method="inverted_cdf")
    assert np.isnan(metrics.percentile_from_hist(np.zeros(3, dtype=np.int64), 0.99))


def _rec(win, src, true, flagged, est):
    n = len(win)
    r = np.zeros(n, dtype=metrics.SOURCES_DTYPE)
    r["win"], r["src"], r["true_count"], r["flagged"], r["est"] = win, src, true, flagged, est
    return r


def test_source_accumulator_false_flags_split_by_window_label():
    # theta_f = 3; windows 0 (benign) and 1 (attack).
    label = np.array([0, 1])
    rec = _rec(
        win=[0, 0, 0, 1, 1, 1, 1],
        src=[1, 2, 3, 4, 5, 6, 7],
        true=[1, 5, 2, 1, 1, 3, 2],
        flagged=[0, 1, 1, 1, 1, 1, 0],
        est=[1, 5, 3, 3, 1, 3, 2],
    )
    acc = metrics.SourceAccumulator(theta_f=3, label=label, is_cms=True)
    acc.update(rec[:3])  # chunked update must be additive
    acc.update(rec[3:])
    m = acc.result()
    # light (true < 3): benign windows: src 1, 3 -> 2 records, flagged: src 3 -> 1.
    assert m["n_light_ben"] == 2 and m["false_flags_ben"] == 1
    assert m["ffr_ben"] == pytest.approx(0.5)
    # attack window: light = src 4, 5, 7 -> 3 records, flagged light: 4, 5 -> 2.
    assert m["n_light_atk"] == 3 and m["false_flags_atk"] == 2
    assert m["ffr_atk"] == pytest.approx(2 / 3)
    assert m["ffr_all"] == pytest.approx(3 / 5)
    assert m["false_flags_per_atk_win"] == pytest.approx(2.0)  # 1 attack window
    assert m["misses"] == 0
    assert m["n_records"] == 7


def test_source_accumulator_counts_misses_and_cms_overestimation():
    label = np.array([0, 1])
    # misses: heavy (true >= 3) but not flagged (src 2) -> misses == 1
    rec = _rec(win=[0, 0, 1, 1], src=[1, 2, 3, 4], true=[1, 4, 1, 1],
               flagged=[0, 0, 0, 0], est=[1, 4, 4, 2])
    acc = metrics.SourceAccumulator(theta_f=3, label=label, is_cms=True)
    acc.update(rec)
    m = acc.result()
    assert m["misses"] == 1
    assert m["overest_mean_ben"] == pytest.approx(0.0)
    assert m["overest_mean_atk"] == pytest.approx((3 + 1) / 2)
    assert m["overest_p99_atk"] == 3


def test_source_accumulator_overestimation_nan_for_non_cms():
    rec = _rec(win=[0], src=[1], true=[1], flagged=[0], est=[0])
    acc = metrics.SourceAccumulator(theta_f=3, label=np.array([0]), is_cms=False)
    acc.update(rec)
    m = acc.result()
    assert np.isnan(m["overest_mean_ben"]) and np.isnan(m["overest_p99_atk"])


def test_source_accumulator_empty_and_no_attack_windows():
    acc = metrics.SourceAccumulator(theta_f=3, label=np.array([0, 0]), is_cms=False)
    m = acc.result()
    assert m["n_records"] == 0 and np.isnan(m["ffr_all"])
    assert np.isnan(m["false_flags_per_atk_win"])  # no attack windows
