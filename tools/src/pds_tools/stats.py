"""Statistics over seeds (Day 4): t-based CIs and Welch CBF-vs-CMS differences.

* :func:`mean_ci`: mean over the finite values and the 95 % half-width
  ``t_{0.975, n-1} * s / sqrt(n)`` (n = number of finite values, reported).
  The half-width is NaN for n < 2.
* :func:`welch_diff`: difference of means ``a - b`` with a 95 % CI from Welch's
  t (Welch-Satterthwaite df); the seeds of the two structures are NOT paired.
  Both samples constant: the CI collapses onto the difference (df NaN).

Needs scipy (t quantiles).

CLI::

    python -m pds_tools.stats
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

import numpy as np
from scipy import stats as _st

from . import aggregate

NAN = float("nan")
NON_METRIC = set(aggregate.KEY_COLUMNS) | set(aggregate.PARAM_COLUMNS) | {
    "attack_rate_sps", "n_windows", "n_atk_windows"}


def _finite(x) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    return x[np.isfinite(x)]


def mean_ci(values, level: float = 0.95) -> tuple[float, float, int]:
    x = _finite(values)
    n = len(x)
    if n == 0:
        return NAN, NAN, 0
    mean = float(x.mean())
    if n < 2:
        return mean, NAN, n
    s = float(x.std(ddof=1))
    half = float(_st.t.ppf(0.5 + level / 2, n - 1)) * s / np.sqrt(n)
    return mean, float(half), n


def welch_diff(a, b, level: float = 0.95) -> dict:
    a, b = _finite(a), _finite(b)
    out = {"n_a": len(a), "n_b": len(b), "diff": NAN, "lo": NAN, "hi": NAN, "df": NAN,
           "significant": False}
    if len(a) == 0 or len(b) == 0:
        return out
    diff = float(a.mean() - b.mean())
    out["diff"] = diff
    if len(a) < 2 or len(b) < 2:
        return out
    va, vb = a.var(ddof=1) / len(a), b.var(ddof=1) / len(b)
    se2 = va + vb
    if se2 == 0:
        out["lo"] = out["hi"] = diff
    else:
        df = se2**2 / (va**2 / (len(a) - 1) + vb**2 / (len(b) - 1))
        half = float(_st.t.ppf(0.5 + level / 2, df)) * float(np.sqrt(se2))
        out.update(df=float(df), lo=diff - half, hi=diff + half)
    out["significant"] = bool(np.isfinite(out["lo"]) and not (out["lo"] <= 0.0 <= out["hi"]))
    return out


def metric_columns(rows) -> list[str]:
    cols = [k for k in rows[0] if k not in NON_METRIC]
    return [k for k in cols if k != "n_records"] + ["n_records"]


def _configs(rows):
    """Rows grouped by (scenario, T, structure, B), keeping first-seen order."""
    groups: dict = {}
    for r in rows:
        groups.setdefault((r["scenario"], r["T"], r["structure"], int(r["B"])), []).append(r)
    return groups


def summary_table(rows, metrics) -> list[dict]:
    out = []
    for (sc, T, st, B), grp in _configs(rows).items():
        for m in metrics:
            mean, half, n = mean_ci([r[m] for r in grp])
            out.append({"scenario": sc, "T": T, "structure": st, "B": B, "metric": m,
                        "n": n, "mean": mean, "ci_half": half,
                        "ci_lo": mean - half if np.isfinite(half) else NAN,
                        "ci_hi": mean + half if np.isfinite(half) else NAN})
    return out


def welch_table(rows, metrics) -> list[dict]:
    groups = _configs(rows)
    out = []
    for (sc, T, st, B), cbf in groups.items():
        if st != "cbf" or (sc, T, "cms", B) not in groups:
            continue
        cms = groups[(sc, T, "cms", B)]
        exact = groups.get((sc, T, "exact", 0))
        for m in metrics:
            w = welch_diff([r[m] for r in cbf], [r[m] for r in cms])
            out.append({
                "scenario": sc, "T": T, "B": B, "metric": m,
                "mean_cbf": mean_ci([r[m] for r in cbf])[0],
                "mean_cms": mean_ci([r[m] for r in cms])[0],
                "diff": w["diff"], "ci_lo": w["lo"], "ci_hi": w["hi"], "df": w["df"],
                "n_cbf": w["n_a"], "n_cms": w["n_b"],
                "significant": int(w["significant"]),
                "exact": mean_ci([r[m] for r in exact])[0] if exact else NAN,
            })
    return out


def _write(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0]))
        wr.writeheader()
        wr.writerows(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--runs", default="results/analysis/metrics_runs.csv")
    ap.add_argument("--outdir", default="results/analysis")
    args = ap.parse_args(argv)
    rows = aggregate.read_rows(Path(args.runs))
    if not rows:
        raise SystemExit(f"no rows in {args.runs}")
    cols = metric_columns(rows)
    out = Path(args.outdir)
    _write(out / "metrics_summary.csv", summary_table(rows, cols))
    _write(out / "welch.csv", welch_table(rows, cols))
    print(f"wrote {out / 'metrics_summary.csv'} and {out / 'welch.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
