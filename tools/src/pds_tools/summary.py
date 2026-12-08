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

Attack-window refinements (label = 1 windows, "atk"; label = 0, "ben"):

* ``sat_frac_atk`` / ``d_rel_err_atk``  the two metrics above restricted to attack windows,
* ``alarms_{f_only,d_only,both}_{atk,ben}``  the alarm attribution counts split by window label,
* ``false_flags_atk_win``  mean number of falsely flagged attack-source records per attack window
  (an absolute count: the ratios below are NaN or noisy when few records are flagged),
* ``f_err_flagged_atk`` / ``f_err_flagged_ben``  ``f_err_flagged`` restricted to records of
  attack sources (``(win, src)`` listed in ``attack_sources.bin``) or to the others.

Table rows are the mean over seeds per (scenario, structure, B).

CLI::

    python -m pds_tools.summary --T 1
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

from . import runs
from . import windows as win

ALARM_KEYS = ("alarms_f_only", "alarms_d_only", "alarms_both")
METRICS = (
    "tpr", "fpr", *ALARM_KEYS, "sat_frac", "d_rel_err", "f_err_flagged", "f_err_nonheavy",
    "cms_overest",
    "sat_frac_atk", "d_rel_err_atk", "f_err_flagged_atk", "f_err_flagged_ben", "false_flags_atk_win",
    *(f"{k}_{g}" for g in ("atk", "ben") for k in ALARM_KEYS),
)
# Columns printed by ``format_table``.
TABLE_COLUMNS = (
    "tpr", "fpr", "sat_frac_atk", "d_rel_err_atk", "f_err_flagged", "f_err_flagged_atk",
    "f_err_flagged_ben", "false_flags_atk_win", *(f"{k}_atk" for k in ALARM_KEYS), *(f"{k}_ben" for k in ALARM_KEYS),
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
    rel = np.abs(D_hat - ref_D) / np.where(ok, ref_D, 1)  # only read where ``ok``

    def attribution(mask):
        return {
            "alarms_f_only": int((mask & alarm & af & ~ad).sum()),
            "alarms_d_only": int((mask & alarm & ~af & ad).sum()),
            "alarms_both": int((mask & alarm & af & ad).sum()),
        }

    all_w = np.ones_like(label)
    out = {
        "tpr": _ratio((alarm & label).sum(), label.sum()),
        "fpr": _ratio((alarm & ~label).sum(), (~label).sum()),
        **attribution(all_w),
        "sat_frac": float(sat.mean()) if len(sat) else float("nan"),
        "d_rel_err": float(rel[ok].mean()) if ok.any() else float("nan"),
        "sat_frac_atk": float(sat[label].mean()) if label.any() else float("nan"),
        "d_rel_err_atk": float(rel[ok & label].mean()) if (ok & label).any() else float("nan"),
    }
    for g, mask in (("atk", label), ("ben", ~label)):
        out.update({f"{k}_{g}": v for k, v in attribution(mask).items()})
    return out


def source_tally(true_count, flagged, est, theta_f: int, is_attack_src=None) -> dict:
    """Integer counts behind the source metrics; additive across chunks."""
    true_count = np.asarray(true_count).astype(np.int64)
    flagged = np.asarray(flagged).astype(bool)
    est = np.asarray(est).astype(np.int64)
    light = true_count < theta_f
    atk = np.zeros_like(flagged) if is_attack_src is None else np.asarray(is_attack_src).astype(bool)
    return {
        "n": len(true_count),
        "flagged": int(flagged.sum()),
        "light": int(light.sum()),
        "flagged_light": int((flagged & light).sum()),
        "flagged_atk": int((flagged & atk).sum()),
        "flagged_light_atk": int((flagged & light & atk).sum()),
        "flagged_ben": int((flagged & ~atk).sum()),
        "flagged_light_ben": int((flagged & light & ~atk).sum()),
        "overest_sum": int((est - true_count).sum()),
    }


def merge_tallies(a: dict, b: dict) -> dict:
    return {k: a[k] + b[k] for k in a}


def tally_metrics(t: dict) -> dict:
    return {
        "f_err_flagged": _ratio(t["flagged_light"], t["flagged"]),
        "f_err_nonheavy": _ratio(t["flagged_light"], t["light"]),
        "cms_overest": _ratio(t["overest_sum"], t["n"]),
        "f_err_flagged_atk": _ratio(t["flagged_light_atk"], t["flagged_atk"]),
        "f_err_flagged_ben": _ratio(t["flagged_light_ben"], t["flagged_ben"]),
    }


def source_metrics(true_count, flagged, est, theta_f: int, is_attack_src=None) -> dict:
    return tally_metrics(source_tally(true_count, flagged, est, theta_f, is_attack_src))


def _keys(rec) -> np.ndarray:
    return (np.asarray(rec["win"]).astype(np.uint64) << np.uint64(32)) | np.asarray(
        rec["src"]).astype(np.uint64)


def attack_keys(attack_sources) -> np.ndarray:
    """Sorted ``(win << 32 | src)`` keys of ``attack_sources.bin``."""
    k = _keys(attack_sources)
    k.sort()
    return k


def mask_from_keys(records, akeys: np.ndarray) -> np.ndarray:
    """True where a ``(win, src)`` record's key is in the sorted ``akeys``."""
    if len(akeys) == 0:
        return np.zeros(len(records), dtype=bool)
    q = _keys(records)
    pos = np.minimum(np.searchsorted(akeys, q), len(akeys) - 1)
    return akeys[pos] == q


def attack_record_mask(records, attack_sources) -> np.ndarray:
    """True where a ``(win, src)`` record is an attack source of that window."""
    return mask_from_keys(records, attack_keys(attack_sources))


SOURCE_CHUNK = 2_000_000  # records per chunk (20 B each): bounds memory for 10 M+ record files


def run_metrics(data: Path, results: Path, run: runs.Run) -> dict:
    params = runs.load_params(data, run.scenario, run.T)
    sc_dir = Path(data) / "scenarios" / run.group
    ref = runs.read_reference_windows(sc_dir / "windows.csv")
    csv, binf, _ = runs.output_paths(results, run)
    w = runs.read_windows_csv(csv)
    w["label"] = ref["label"]
    m = window_metrics(w, ref["D"])
    akeys = attack_keys(np.fromfile(sc_dir / "attack_sources.bin", dtype=win.HEAVY_DTYPE))
    src = np.memmap(binf, dtype=runs.SOURCES_DTYPE, mode="r") if binf.stat().st_size else \
        np.empty(0, dtype=runs.SOURCES_DTYPE)
    tally = None
    for i in range(0, len(src), SOURCE_CHUNK):
        c = np.asarray(src[i:i + SOURCE_CHUNK])
        t = source_tally(c["true_count"], c["flagged"], c["est"], params.theta_f,
                         mask_from_keys(c, akeys))
        tally = t if tally is None else merge_tallies(tally, t)
    tally = tally if tally is not None else source_tally([], [], [], params.theta_f)
    m.update(tally_metrics(tally))
    n_atk_win = int(np.asarray(ref["label"]).sum())
    m["false_flags_atk_win"] = _ratio(tally["flagged_light_atk"], n_atk_win)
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


def format_table(rows, columns=TABLE_COLUMNS) -> str:
    head = ["scen", "struct", "B", "n", *columns]
    lines = [" ".join(f"{h:>{max(len(h), 7)}}" for h in head)]
    for (sc, st, b, n), m in rows:
        cells = [f"{sc:>7}", f"{st:>7}", f"{b:>7}", f"{n:>7}"]
        for k in columns:
            v = m[k]
            cells.append(f"{v:>{max(len(k), 7)}.1f}" if k.startswith("alarms_")
                         else f"{v:>{max(len(k), 7)}.4g}")
        lines.append(" ".join(cells))
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", default="data")
    ap.add_argument("--results", default="results")
    ap.add_argument("--T", default="1")
    ap.add_argument("--scenarios", nargs="+", default=list(runs.SCENARIOS))
    args = ap.parse_args(argv)
    rows = summarize(Path(args.data), Path(args.results), runs.t_tag(args.T), args.scenarios)
    print(format_table(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
