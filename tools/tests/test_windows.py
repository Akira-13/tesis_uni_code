"""Tests for pure windowing / exact per-window ground truth / percentiles."""

import numpy as np
import pytest

from pds_tools import windows as w

S = 1_000_000  # 1 s in microseconds


def arr(xs, dt="i8"):
    return np.array(xs, dtype=dt)


def test_half_split_time():
    assert w.half_split_time(0, 100) == 50
    assert w.half_split_time(10, 21) == 15  # integer floor of the midpoint


def test_split_halves_boundary_goes_to_second_half():
    t = arr([0, 10, 49, 50, 51, 100])
    i = w.split_halves(t, split=50)
    assert i == 3  # first half = t[:3], second = t[3:]
    assert t[:i].tolist() == [0, 10, 49]
    assert t[i:].tolist() == [50, 51, 100]


def test_n_windows_for_half_open():
    assert w.n_windows_for(0, 10 * S, S) == 10
    assert w.n_windows_for(0, 10 * S + 1, S) == 11  # partial last window counts
    assert w.n_windows_for(5, 5, S) == 0


def test_window_stats_exact_with_empty_windows_and_boundaries():
    # windows of 1 s starting at 0, 5 windows
    t = arr([0, 1, 999_999, S, 2 * S + 5, 2 * S + 6, 2 * S + 7, 4 * S - 1 + S])
    src = arr([1, 1, 2, 3, 1, 1, 1, 9], "u4")
    st = w.window_stats(t, src, start=0, n_windows=5, T_us=S)
    assert st.R.tolist() == [3, 1, 3, 0, 1]
    assert st.D.tolist() == [2, 1, 1, 0, 1]
    assert st.Fmax.tolist() == [2, 1, 3, 0, 1]
    assert st.n_attack.tolist() == [0, 0, 0, 0, 0]
    assert st.label.tolist() == [0, 0, 0, 0, 0]


def test_window_stats_labels_from_attack_flag():
    t = arr([0, 10, S + 1, 3 * S])
    src = arr([1, 2, 3, 4], "u4")
    atk = arr([0, 1, 0, 0], "u1")
    st = w.window_stats(t, src, 0, 4, S, is_attack=atk)
    assert st.label.tolist() == [1, 0, 0, 0]
    assert st.n_attack.tolist() == [1, 0, 0, 0]


def test_window_stats_rejects_out_of_range_events():
    src = arr([1], "u4")
    with pytest.raises(ValueError):
        w.window_stats(arr([5 * S]), src, 0, 5, S)  # exactly at end: outside
    with pytest.raises(ValueError):
        w.window_stats(arr([-1]), src, 0, 5, S)


def test_window_stats_no_events_all_zero():
    st = w.window_stats(arr([]), arr([], "u4"), 0, 3, S)
    assert st.R.tolist() == [0, 0, 0] and st.Fmax.tolist() == [0, 0, 0]


def test_window_stats_other_T_and_offset_start():
    start = 1000
    t = arr([start, start + 499_999, start + 500_000, start + 1_000_000])
    src = arr([1, 1, 2, 2], "u4")
    st = w.window_stats(t, src, start, 3, S // 2)
    assert st.R.tolist() == [2, 1, 1]
    assert st.D.tolist() == [1, 1, 1]


def test_heavy_sources_threshold():
    t = arr([0, 1, 2, 3, S, S + 1])
    src = arr([7, 7, 7, 8, 8, 8], "u4")
    st = w.window_stats(t, src, 0, 2, S)
    h = w.heavy_sources(st, theta_f=2)
    assert h.dtype == w.HEAVY_DTYPE
    assert h.tolist() == [(0, 7, 3), (1, 8, 2)]
    assert len(w.heavy_sources(st, theta_f=4)) == 0


def test_attack_sources_per_window():
    t = arr([0, 1, 2, S, S + 1])
    src = arr([5, 5, 6, 5, 6], "u4")
    atk = arr([1, 1, 0, 0, 1], "u1")
    st = w.window_stats(t, src, 0, 2, S, is_attack=atk)
    a = w.attack_sources(st)
    assert a.tolist() == [(0, 5, 2), (1, 6, 1)]


def test_percentile_higher_is_an_observed_value_and_conservative():
    x = np.arange(1, 101)  # 1..100
    assert w.percentile_higher(x, 99) == 99 or w.percentile_higher(x, 99) == 100
    # method="higher": index of 99th percentile = 0.99*99 = 98.01 -> ceil -> 99 -> value 100
    assert w.percentile_higher(x, 99) == 100
    assert w.percentile_higher(np.array([3, 3, 3, 7]), 99) == 7
    assert w.percentile_higher(np.array([4]), 99) == 4


def test_percentile_higher_empty_raises():
    with pytest.raises(ValueError):
        w.percentile_higher(np.array([], dtype=int), 99)
