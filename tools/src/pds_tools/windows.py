"""Pure windowing primitives: halves, exact per-window ground truth, percentiles.

All timestamps are integer microseconds (``int64``). Windows are consecutive,
disjoint, half-open intervals ``[start + i*T, start + (i+1)*T)`` aligned to an
explicit ``start`` (first packet for calibration, evaluation-half start for
scenarios). Nothing here touches the filesystem, so every function can be
tested on tiny synthetic arrays.

Exact per-window quantities (the ground truth the sketches are compared to):

* ``R``    number of SYN events in the window,
* ``D``    number of distinct sources,
* ``Fmax`` largest per-source event count,
* ``label`` 1 if the window holds at least one attack event, else 0.

Empty windows are kept (``R = D = Fmax = 0``, label 0): they count toward the
false-positive rate. Only calibration percentiles skip them (see
``calibrate``).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# One record per (window, source) pair that is reported in a side file.
HEAVY_DTYPE = np.dtype([("win", "<u4"), ("src", "<u4"), ("count", "<u4")])


def half_split_time(t_first: int, t_last: int) -> int:
    """Midpoint ``t_first + (t_last - t_first) / 2`` (integer floor)."""
    return int(t_first + (t_last - t_first) // 2)


def split_halves(t_sorted: np.ndarray, split: int) -> int:
    """Index of the first event of the second half.

    ``t_sorted[:i]`` is the first half (``t < split``), ``t_sorted[i:]`` the
    second (``t >= split``); an event exactly at ``split`` belongs to the
    second half.
    """
    return int(np.searchsorted(t_sorted, split, side="left"))


def n_windows_for(start: int, end: int, T_us: int) -> int:
    """Windows needed to cover the half-open interval ``[start, end)``."""
    if end <= start:
        return 0
    return -(-(end - start) // T_us)  # ceil division


@dataclass
class WindowStats:
    """Exact per-window statistics plus the per-(window, source) counts."""

    start: int
    T_us: int
    R: np.ndarray
    D: np.ndarray
    Fmax: np.ndarray
    n_attack: np.ndarray
    # Sparse per-(window, source) counts over all events, sorted by (win, src).
    pair_win: np.ndarray
    pair_src: np.ndarray
    pair_count: np.ndarray
    # Same, restricted to attack events.
    atk_win: np.ndarray
    atk_src: np.ndarray
    atk_count: np.ndarray

    @property
    def n_windows(self) -> int:
        return len(self.R)

    @property
    def label(self) -> np.ndarray:
        return (self.n_attack > 0).astype(np.uint8)


def _pair_counts(win: np.ndarray, src: np.ndarray):
    key = (win.astype(np.uint64) << np.uint64(32)) | src.astype(np.uint64)
    uk, cnt = np.unique(key, return_counts=True)
    return (
        (uk >> np.uint64(32)).astype(np.int64),
        (uk & np.uint64(0xFFFFFFFF)).astype(np.uint32),
        cnt.astype(np.int64),
    )


def window_stats(
    t: np.ndarray,
    src: np.ndarray,
    start: int,
    n_windows: int,
    T_us: int,
    is_attack: np.ndarray | None = None,
) -> WindowStats:
    """Exact R, D, Fmax and attack counts for ``n_windows`` windows of ``T_us``.

    Every event must fall inside ``[start, start + n_windows * T_us)``;
    anything else is a caller bug and raises ``ValueError``.
    """
    t = np.asarray(t, dtype=np.int64)
    src = np.asarray(src, dtype=np.uint32)
    if len(t) and (t.min() < start or t.max() >= start + n_windows * T_us):
        raise ValueError("event outside the windowed interval")
    win = (t - start) // T_us

    pw, ps, pc = _pair_counts(win, src)
    R = np.zeros(n_windows, dtype=np.int64)
    Fmax = np.zeros(n_windows, dtype=np.int64)
    np.add.at(R, pw, pc)
    np.maximum.at(Fmax, pw, pc)
    D = np.bincount(pw, minlength=n_windows).astype(np.int64)

    if is_attack is None:
        n_attack = np.zeros(n_windows, dtype=np.int64)
        aw = np.empty(0, np.int64)
        asrc = np.empty(0, np.uint32)
        ac = np.empty(0, np.int64)
    else:
        mask = np.asarray(is_attack).astype(bool)
        n_attack = np.bincount(win[mask], minlength=n_windows).astype(np.int64)
        aw, asrc, ac = _pair_counts(win[mask], src[mask])
    return WindowStats(start, T_us, R, D, Fmax, n_attack, pw, ps, pc, aw, asrc, ac)


def _pairs_to_records(win, src, cnt) -> np.ndarray:
    out = np.empty(len(win), dtype=HEAVY_DTYPE)
    out["win"], out["src"], out["count"] = win, src, cnt
    return out


def heavy_sources(st: WindowStats, theta_f: int) -> np.ndarray:
    """Per-window sources whose exact event count is ``>= theta_f``."""
    m = st.pair_count >= theta_f
    return _pairs_to_records(st.pair_win[m], st.pair_src[m], st.pair_count[m])


def attack_sources(st: WindowStats) -> np.ndarray:
    """Per-window attack sources with their attack-event counts."""
    return _pairs_to_records(st.atk_win, st.atk_src, st.atk_count)


def percentile_higher(values: np.ndarray, q: float) -> int:
    """``q``-th percentile with ``method="higher"``.

    Returns the smallest *observed* value at or above the interpolated
    quantile position, so thresholds are integers that occur in the data and
    never under-estimate the quantile.
    """
    values = np.asarray(values)
    if values.size == 0:
        raise ValueError("percentile of an empty set")
    return int(np.percentile(values, q, method="higher"))
