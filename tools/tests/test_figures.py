"""Figure helpers: theory curves and a render smoke test (matplotlib/scipy needed)."""

import numpy as np
import pytest

scipy_stats = pytest.importorskip("scipy.stats")
pytest.importorskip("matplotlib")

from pds_tools import figures  # noqa: E402


@pytest.mark.parametrize("theta,k,m,n", [(3, 2, 1638, 100), (3, 8, 26214, 5000), (3, 4, 3276, 20000)])
def test_pfp_cbf_matches_binomial_tail(theta, k, m, n):
    ref = scipy_stats.binom.sf(theta - 1, k * n, 1.0 / m) ** k
    assert figures.pfp_cbf(theta, k, m, n) == pytest.approx(ref, rel=1e-9)


def test_pfp_cbf_edge_cases():
    assert figures.pfp_cbf(3, 2, 100, 0) == 0.0  # fewer increments than theta
    assert figures.pfp_cbf(0, 2, 100, 5) == 1.0
    assert np.isnan(figures.pfp_cbf(3, 0, 100, 5))
    assert figures.pfp_cbf(3, 2, 1, 5) == 1.0  # a single counter
    # monotone in the number of insertions
    p = [figures.pfp_cbf(3, 2, 1638, n) for n in (10, 100, 1000, 10000)]
    assert p == sorted(p) and p[-1] <= 1.0


def test_saturation_rates_use_distinct_sources_per_window():
    # CBF: (m/k) ln m ; CMS: w ln w ; both divided by T to get SYN/s.
    assert figures.saturation_rate("cbf", m=1000, k=2, w=0, T=1.0) == pytest.approx(500 * np.log(1000))
    assert figures.saturation_rate("cms", m=0, k=0, w=64, T=2.0) == pytest.approx(64 * np.log(64) / 2)


def test_summary_lookup_roundtrip(tmp_path):
    p = tmp_path / "s.csv"
    p.write_text("scenario,T,structure,B,metric,n,mean,ci_half,ci_lo,ci_hi\n"
                 "E0,1,cbf,1024,fpr,10,0.5,0.1,0.4,0.6\nE0,1,exact,0,fpr,1,0.2,nan,nan,nan\n")
    S = figures.load_summary(p)
    v = S.get("E0", "1", "cbf", 1024, "fpr")
    assert v.mean == 0.5 and v.half == pytest.approx(0.1) and v.n == 10
    assert np.isnan(S.get("E0", "1", "exact", 0, "fpr").half)
    assert S.get("E9", "1", "cbf", 1024, "fpr") is None


def test_render_d_error_figure_smoke(tmp_path):
    rows = ["scenario,T,structure,B,metric,n,mean,ci_half,ci_lo,ci_hi"]
    for sc in ("E0", "E2"):
        for st in ("cbf", "cms"):
            for B in (1024, 2048, 4096, 8192, 16384):
                for metric in ("d_rel_err_all", "d_rel_err_ben", "d_rel_err_atk"):
                    rows.append(f"{sc},1,{st},{B},{metric},10,{0.01 * B / 1024},0.001,0,0")
        rows.append(f"{sc},1,exact,0,d_rel_err_all,1,0,nan,nan,nan")
    p = tmp_path / "s.csv"
    p.write_text("\n".join(rows) + "\n")
    S = figures.load_summary(p)
    out = tmp_path / "figs"
    figures.save(figures.fig_d_error(S), out, "f4_test", png_dir=out)
    for ext in ("pdf", "svg", "png"):
        assert (out / f"f4_test.{ext}").stat().st_size > 1000


def test_pfp_cbf_inserted_counts_the_sources_own_increment():
    # The queried source already contributed 1 increment to each of its k counters,
    # so each needs theta-1 more from the other k(n-1) increments.
    theta, k, m, n = 3, 8, 6553, 3000
    ref = scipy_stats.binom.sf(theta - 2, k * (n - 1), 1.0 / m) ** k
    assert figures.pfp_cbf_inserted(theta, k, m, n) == pytest.approx(ref, rel=1e-9)
    assert figures.pfp_cbf_inserted(theta, k, m, n) > figures.pfp_cbf(theta, k, m, n)
    assert figures.pfp_cbf_inserted(theta, k, m, 1) == 0.0  # alone: its own counters hold 1 < theta
    assert figures.pfp_cbf_inserted(1, k, m, 5) == 1.0  # theta = 1: the source itself reaches it
