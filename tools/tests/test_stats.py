"""Seed statistics: mean +- t-CI per configuration and Welch CBF-CMS differences."""

import numpy as np
import pytest

scipy_stats = pytest.importorskip("scipy.stats")

from pds_tools import stats  # noqa: E402

nan = float("nan")


def test_mean_ci_uses_t_distribution_with_n_minus_1_df():
    x = np.array([1.0, 2.0, 4.0, 4.5, 7.0, 3.0, 2.5, 5.0, 6.0, 3.5])
    mean, half, n = stats.mean_ci(x)
    assert n == 10 and mean == pytest.approx(x.mean())
    t = scipy_stats.t.ppf(0.975, 9)
    assert t == pytest.approx(2.262157, abs=1e-5)
    assert half == pytest.approx(t * x.std(ddof=1) / np.sqrt(10))


def test_mean_ci_ignores_nan_and_reports_n():
    x = [1.0, nan, 3.0, nan, 5.0]
    mean, half, n = stats.mean_ci(x)
    assert n == 3 and mean == pytest.approx(3.0)
    assert half == pytest.approx(scipy_stats.t.ppf(0.975, 2) * 2.0 / np.sqrt(3))


def test_mean_ci_degenerate_cases():
    m, h, n = stats.mean_ci([nan, nan])
    assert np.isnan(m) and np.isnan(h) and n == 0
    m, h, n = stats.mean_ci([2.0, nan])
    assert m == 2.0 and np.isnan(h) and n == 1  # CI undefined with a single value
    m, h, n = stats.mean_ci([3.0] * 10)
    assert m == 3.0 and h == 0.0 and n == 10


def test_welch_matches_scipy():
    a = np.array([0.9, 1.1, 1.0, 1.3, 0.8, 1.2, 1.05, 0.95, 1.15, 1.0])
    b = np.array([1.5, 1.9, 1.6, 2.4, 1.2, 1.8, 2.0, 1.7, 1.4, 2.2])
    w = stats.welch_diff(a, b)
    ref = scipy_stats.ttest_ind(a, b, equal_var=False)
    ci = ref.confidence_interval(0.95)
    assert w["diff"] == pytest.approx(a.mean() - b.mean())
    assert w["df"] == pytest.approx(ref.df)
    assert w["lo"] == pytest.approx(ci.low) and w["hi"] == pytest.approx(ci.high)
    assert w["n_a"] == 10 and w["n_b"] == 10
    assert w["significant"] is True


def test_welch_handles_nan_and_unequal_n():
    a = [1.0, 2.0, 3.0, nan]
    b = [1.0, 2.0, 3.0, 4.0, 5.0]
    w = stats.welch_diff(a, b)
    ref = scipy_stats.ttest_ind([1.0, 2.0, 3.0], b, equal_var=False)
    assert (w["n_a"], w["n_b"]) == (3, 5)
    assert w["df"] == pytest.approx(ref.df)
    assert w["significant"] is False  # CI contains 0


def test_welch_zero_variance_and_too_few_values():
    w = stats.welch_diff([1.0] * 10, [3.0] * 10)
    assert w["diff"] == -2.0 and w["lo"] == -2.0 and w["hi"] == -2.0
    assert w["significant"] is True
    w = stats.welch_diff([1.0] * 10, [1.0] * 10)
    assert w["diff"] == 0.0 and w["significant"] is False
    w = stats.welch_diff([1.0], [1.0, 2.0])
    assert np.isnan(w["lo"]) and np.isnan(w["hi"]) and w["significant"] is False


def _rows():
    rows = []
    for seed in range(10):
        for st, base in (("cbf", 1.0), ("cms", 2.0)):
            rows.append({"scenario": "E4", "T": "1", "structure": st, "B": 1024, "seed": seed,
                         "tpr": base + 0.01 * seed, "latency_s": nan if seed == 0 else base})
    rows.append({"scenario": "E4", "T": "1", "structure": "exact", "B": 0, "seed": 0,
                 "tpr": 5.0, "latency_s": 0.5})
    return rows


def test_summary_table_one_row_per_config_and_metric():
    out = stats.summary_table(_rows(), ["tpr", "latency_s"])
    by = {(r["structure"], r["metric"]): r for r in out}
    r = by[("cbf", "tpr")]
    assert r["n"] == 10 and r["mean"] == pytest.approx(1.045)
    assert r["ci_half"] == pytest.approx(
        scipy_stats.t.ppf(0.975, 9) * np.std([0.01 * s for s in range(10)], ddof=1) / np.sqrt(10))
    assert by[("cms", "latency_s")]["n"] == 9  # NaN seed excluded, n reported
    ex = by[("exact", "tpr")]
    assert ex["mean"] == 5.0 and ex["n"] == 1 and np.isnan(ex["ci_half"])


def test_welch_table_difference_cbf_minus_cms_with_exact_reference():
    out = stats.welch_table(_rows(), ["tpr"])
    assert len(out) == 1
    r = out[0]
    assert (r["scenario"], r["T"], r["B"], r["metric"]) == ("E4", "1", 1024, "tpr")
    assert r["diff"] == pytest.approx(-1.0)  # CBF - CMS
    assert r["mean_cbf"] == pytest.approx(1.045) and r["mean_cms"] == pytest.approx(2.045)
    assert r["exact"] == 5.0
    assert r["significant"] == 1
