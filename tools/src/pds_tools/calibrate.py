"""Threshold calibration on the calibration half of the benign trace.

Thresholds are the 99th percentile (``numpy`` ``method="higher"``: smallest
observed value at or above the quantile position) of the exact per-window
``R``, ``Fmax`` and ``D`` over the **non-empty** windows of the calibration
half. Restricting to non-empty windows matches the exploratory tables of the
methodology; empty windows would otherwise drag every percentile to zero.

``f_max`` is the largest per-source event count seen in any calibration
window.

Sanity checks recorded in the JSON (``checks`` / ``warnings``):

* CBF counters are 5 bits wide, so ``max(theta_f, f_max) <= 31`` is needed
  (violations are reported as warnings; the experiment may still proceed).
* ``theta_D`` must stay below the linear-counting saturation point of every
  structure for budgets B in {1, 2, 4, 8, 16} KiB (1 KiB = 1024 bytes):
  CBF ``(m/k) ln m`` with ``m = floor(8 B / 5)`` 5-bit counters and
  ``k = (2, 4, 8, 8, 8)``; CMS ``w ln w`` with d = 4 rows of 32-bit counters,
  ``w = B / 16``. A violation is an ``AssertionError``.

CLI::

    python -m pds_tools.calibrate --benign data/interim/benign_events.bin \
        --T 1 --out data/calibration
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np

from . import events as ev
from . import windows as win

PERCENTILE = 99
PERCENTILE_METHOD = "higher"
US = 1_000_000
BUDGETS_KIB = (1, 2, 4, 8, 16)
CBF_K = {1: 2, 2: 4, 4: 8, 8: 8, 16: 8}
CBF_COUNTER_MAX = 31  # 5-bit counters
CMS_ROWS = 4


def saturation_points() -> dict[str, dict[int, float]]:
    """Linear-counting saturation per structure and budget (bytes)."""
    cbf, cms = {}, {}
    for kib in BUDGETS_KIB:
        b = kib * 1024
        m = (8 * b) // 5
        cbf[b] = (m / CBF_K[kib]) * math.log(m)
        w = b // (CMS_ROWS * 4)
        cms[b] = w * math.log(w)
    return {"CBF": cbf, "CMS": cms}


def min_saturation() -> float:
    sat = saturation_points()
    return min(min(sat["CBF"].values()), min(sat["CMS"].values()))


def check_theta_d(theta_d: int) -> float:
    """Assert ``theta_d`` is below every saturation point; return the minimum."""
    s = min_saturation()
    assert theta_d < s, f"theta_D={theta_d} >= smallest saturation point {s:.1f}"
    return s


def calibrate(t, src, start: int, end: int, T_us: int) -> dict:
    """Calibrate on events in ``[start, end)`` with windows of ``T_us``."""
    n = win.n_windows_for(start, end, T_us)
    st = win.window_stats(t, src, start, n, T_us)
    nonempty = st.R > 0
    if not nonempty.any():
        raise ValueError("calibration interval contains no events")
    theta_r = win.percentile_higher(st.R[nonempty], PERCENTILE)
    theta_f = win.percentile_higher(st.Fmax[nonempty], PERCENTILE)
    theta_d = win.percentile_higher(st.D[nonempty], PERCENTILE)
    f_max = int(st.Fmax.max())

    sat = check_theta_d(theta_d)
    cbf_ok = max(theta_f, f_max) <= CBF_COUNTER_MAX
    warnings = []
    if not cbf_ok:
        warnings.append(
            f"max(theta_f, f_max)={max(theta_f, f_max)} exceeds the 5-bit CBF "
            f"counter limit of {CBF_COUNTER_MAX}"
        )
    return {
        "T_us": int(T_us),
        "T_s": T_us / US,
        "interval_us": [int(start), int(end)],
        "n_windows": int(n),
        "n_nonempty": int(nonempty.sum()),
        "percentile": PERCENTILE,
        "percentile_method": PERCENTILE_METHOD,
        "percentile_scope": "non-empty windows only",
        "theta_R": theta_r,
        "theta_f": theta_f,
        "theta_D": theta_d,
        "f_max": f_max,
        "checks": {
            "cbf_counter_ok": bool(cbf_ok),
            "min_saturation": sat,
            "theta_D_below_saturation": True,
        },
        "warnings": warnings,
    }


def calibration_path(directory, T_s: float) -> Path:
    return Path(directory) / f"T{T_s:g}.json"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--benign", required=True, help="benign events .bin")
    ap.add_argument("--T", type=float, nargs="+", default=[1.0], help="window seconds")
    ap.add_argument("--out", default="data/calibration")
    args = ap.parse_args(argv)

    events = ev.read_events(args.benign)
    t = np.asarray(events["t_us"])
    if len(t) == 0:
        raise SystemExit("no benign events")
    if not np.all(t[1:] >= t[:-1]):
        order = np.argsort(t, kind="stable")
        events = events[order]
        t = np.asarray(events["t_us"])
    split = win.half_split_time(int(t[0]), int(t[-1]))
    i = win.split_halves(t, split)
    cal_t, cal_src = t[:i], np.asarray(events["src"])[:i]
    Path(args.out).mkdir(parents=True, exist_ok=True)
    for T_s in args.T:
        T_us = int(round(T_s * US))
        c = calibrate(cal_t, cal_src, int(t[0]), split, T_us)
        c["benign_events"] = str(args.benign)
        c["split_us"] = split
        path = calibration_path(args.out, T_s)
        path.write_text(json.dumps(c, indent=2) + "\n")
        print(f"T={T_s:g}s: {path}  thetas R/f/D = "
              f"{c['theta_R']}/{c['theta_f']}/{c['theta_D']}  f_max={c['f_max']}  "
              f"windows={c['n_windows']} nonempty={c['n_nonempty']}"
              + (f"  WARN {c['warnings']}" if c["warnings"] else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
