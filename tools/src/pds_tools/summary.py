"""Quick sanity summary of the experiment matrix (no figures; analysis is later).

Per run:

* ``tpr`` / ``fpr``      alarm rate over label=1 / label=0 windows,
* ``alarms_f_only`` / ``alarms_d_only`` / ``alarms_both``  alarmed windows by
  which condition fired (``alarm_f`` / ``alarm_d``),
* ``sat_frac``           fraction of saturated windows,
* ``d_rel_err``          mean |D_hat - D| / D over non-saturated, non-empty windows,
* ``f_err_flagged``      fraction of flagged (window, source) records whose true
  count is below theta_f,
* ``f_err_nonheavy``     fraction of non-heavy records (true count < theta_f)
  that are flagged,
* ``cms_overest``        mean (est - true) over all records (CMS only).

Table rows are the mean over seeds per (scenario, structure, B).

CLI::

    python -m pds_tools.summary --T 1
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

from . import runs

METRICS = (
    "tpr", "fpr", "alarms_f_only", "alarms_d_only", "alarms_both", "sat_frac",
    "d_rel_err", "f_err_flagged", "f_err_nonheavy", "cms_overest",
)


def _ratio(num: float, den: float) -> float:
    return float(num) / float(den) if den else float("nan")


def window_metrics(w: dict, ref_D: np.ndarray) -> dict:
    label = np.asarray(w["label"]).astype(bool)
    alarm = np.asarray(w["alarm"]).astype(bool)
    af = np.asarray(w["alarm_f"]).astype(bool)
    ad = np.asarray(w["alarm_d"]).astype(bool)
    sat = np.asarray(w["saturated"]).astype(bool)
    D_hat = np.asarray(w["D_hat"], dtype=float)
    ref_D = np.asarray(ref_D, dtype=float)

    ok = ~sat & (ref_D > 0)
    rel = np.abs(D_hat[ok] - ref_D[ok]) / ref_D[ok]
    return {
        "tpr": _ratio((alarm & label).sum(), label.sum()),
        "fpr": _ratio((alarm & ~label).sum(), (~label).sum()),
        "alarms_f_only": int((alarm & af & ~ad).sum()),
        "alarms_d_only": int((alarm & ~af & ad).sum()),
        "alarms_both": int((alarm & af & ad).sum()),
        "sat_frac": float(sat.mean()) if len(sat) else float("nan"),
        "d_rel_err": float(rel.mean()) if rel.size else float("nan"),
    }


def source_metrics(true_count, flagged, est, theta_f: int) -> dict:
    true_count = np.asarray(true_count).astype(np.int64)
    flagged = np.asarray(flagged).astype(bool)
    est = np.asarray(est).astype(np.int64)
    light = true_count < theta_f
    return {
        "f_err_flagged": _ratio((flagged & light).sum(), flagged.sum()),
        "f_err_nonheavy": _ratio((flagged & light).sum(), light.sum()),
        "cms_overest": float((est - true_count).mean()) if len(est) else float("nan"),
    }


def run_metrics(data: Path, results: Path, run: runs.Run) -> dict:
    params = runs.load_params(data, run.scenario, run.T)
    ref = runs.read_reference_windows(Path(data) / "scenarios" / run.group / "windows.csv")
    csv, binf, _ = runs.output_paths(results, run)
    w = runs.read_windows_csv(csv)
    w["label"] = ref["label"]
    m = window_metrics(w, ref["D"])
    src = runs.read_sources(binf)
    m.update(source_metrics(src["true_count"], src["flagged"], src["est"], params.theta_f))
    if run.structure != "cms":
        m["cms_overest"] = float("nan")
    return m


def summarize(data, results, T="1", scenarios=runs.SCENARIOS, structures=runs.STRUCTURES,
              budgets=runs.BUDGETS, seeds=runs.SEEDS) -> list[tuple]:
    """Rows ``((scenario, structure, B, n_seeds), {metric: mean over seeds})``."""
    rows = []
    for sc in scenarios:
        for st in structures:
            for b in budgets:
                ms = []
                for seed in seeds:
                    r = runs.Run(sc, runs.t_tag(T), st, b, seed)
                    if runs.is_done(results, r):
                        ms.append(run_metrics(data, results, r))
                if not ms:
                    continue
                mean = {k: float(np.nanmean([m[k] for m in ms])) if not all(
                    np.isnan(m[k]) for m in ms) else float("nan") for k in METRICS}
                rows.append(((sc, st, b, len(ms)), mean))
    return rows


def format_table(rows) -> str:
    head = ["scen", "struct", "B", "n", *METRICS]
    lines = [" ".join(f"{h:>14}" if i >= 4 else f"{h:>7}" for i, h in enumerate(head))]
    for (sc, st, b, n), m in rows:
        cells = [f"{sc:>7}", f"{st:>7}", f"{b:>7}", f"{n:>7}"]
        for k in METRICS:
            v = m[k]
            if k.startswith("alarms_"):
                cells.append(f"{v:>14.1f}")
            else:
                cells.append(f"{v:>14.4g}")
        lines.append(" ".join(cells))
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", default="data")
    ap.add_argument("--results", default="results")
    ap.add_argument("--T", default="1")
    args = ap.parse_args(argv)
    rows = summarize(Path(args.data), Path(args.results), runs.t_tag(args.T))
    print(format_table(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
