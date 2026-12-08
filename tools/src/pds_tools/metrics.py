"""Per-run metric definitions (Day 4). Pure numpy; no scipy/matplotlib.

Definitions follow the thesis methodology (section "Metricas y analisis"):

Detection (per window, against the scenario label)
    ``tp, fp, tn, fn``, ``tpr = tp/(tp+fn)``, ``fpr = fp/(fp+tn)``,
    ``precision = tp/(tp+fp)``, ``f1 = 2*precision*tpr/(precision+tpr)``.
    Undefined ratios are NaN: ``tpr`` without attack windows, ``fpr`` without
    benign windows, ``precision`` without any alarm, ``f1`` whenever ``tpr`` or
    ``precision`` is undefined (it is 0 when both are defined and zero).

Latency
    Seconds from ``t0`` to the END of the first alarmed window whose index is
    >= the window that contains ``t0``. NaN when the scenario has no ``t0``
    (E0) or no alarm occurs from that window on (missed attack).

F component (frequency), over (window, source) records
    A record is *light* if ``true_count < theta_f``; a *false flag* is a light
    record that the structure flags. ``ffr_* = false_flags_* / n_light_*`` is the
    fraction of sources reported as reaching ``theta_f`` without having done so
    (comparable to ``p_fp``); ``*_atk`` / ``*_ben`` restrict to records of
    windows labelled attack / benign. ``false_flags_per_atk_win`` is the
    absolute count per attack window. ``misses`` counts heavy records
    (``true_count >= theta_f``) that are not flagged; the structures have no
    false negatives, so it must be 0. CMS only: mean and p99 of
    ``est - true_count`` over records, split benign / attack windows (p99 is
    the smallest value whose empirical CDF reaches 0.99).

D component (cardinality)
    ``d_rel_err_*`` = mean ``|D_hat - D| / D`` over non-saturated windows with
    ``D > 0``; ``sat_frac_*`` = saturated windows / windows of the group.
    Groups: ``ben`` (label 0), ``atk`` (label 1), ``all``.
"""

from __future__ import annotations

import numpy as np

# Layout of the per-(window, source) records written by pds_run (runner/output.h).
SOURCES_DTYPE = np.dtype(
    [("win", "<u4"), ("src", "<u4"), ("true_count", "<u4"), ("flagged", "u1"),
     ("pad", "V3"), ("est", "<u4")]
)
assert SOURCES_DTYPE.itemsize == 20

NAN = float("nan")


def _ratio(num, den) -> float:
    return float(num) / float(den) if den else NAN


def detection_counts(label, alarm) -> dict:
    label = np.asarray(label).astype(bool)
    alarm = np.asarray(alarm).astype(bool)
    tp = int((label & alarm).sum())
    fn = int((label & ~alarm).sum())
    fp = int((~label & alarm).sum())
    tn = int((~label & ~alarm).sum())
    tpr = _ratio(tp, tp + fn)
    fpr = _ratio(fp, fp + tn)
    precision = _ratio(tp, tp + fp)
    if np.isnan(tpr) or np.isnan(precision):
        f1 = NAN
    elif precision + tpr == 0:
        f1 = 0.0
    else:
        f1 = 2 * precision * tpr / (precision + tpr)
    return {"tp": tp, "fp": fp, "tn": tn, "fn": fn, "tpr": tpr, "fpr": fpr,
            "precision": precision, "f1": f1}


def detection_latency(alarm, t_start_us, T_us: int, t0_us) -> float:
    """Seconds from ``t0`` to the end of the first alarmed window at/after ``t0``'s window."""
    if t0_us is None:
        return NAN
    alarm = np.asarray(alarm).astype(bool)
    t_start = np.asarray(t_start_us, dtype=np.int64)
    i0 = int(np.searchsorted(t_start, t0_us, side="right")) - 1
    i0 = max(i0, 0)
    hits = np.flatnonzero(alarm[i0:])
    if len(hits) == 0:
        return NAN
    j = i0 + int(hits[0])
    return float(int(t_start[j]) + int(T_us) - int(t0_us)) / 1e6


def alarm_attribution(label, alarm, alarm_f, alarm_d) -> dict:
    label = np.asarray(label).astype(bool)
    alarm = np.asarray(alarm).astype(bool)
    af = np.asarray(alarm_f).astype(bool)
    ad = np.asarray(alarm_d).astype(bool)
    out = {}
    for g, mask in (("atk", label), ("ben", ~label)):
        out[f"alarms_f_only_{g}"] = int((mask & alarm & af & ~ad).sum())
        out[f"alarms_d_only_{g}"] = int((mask & alarm & ~af & ad).sum())
        out[f"alarms_both_{g}"] = int((mask & alarm & af & ad).sum())
    return out


def d_metrics(label, saturated, D_hat, D_ref) -> dict:
    label = np.asarray(label).astype(bool)
    sat = np.asarray(saturated).astype(bool)
    D_hat = np.asarray(D_hat, dtype=float)
    D_ref = np.asarray(D_ref, dtype=float)
    ok = ~sat & (D_ref > 0)
    rel = np.abs(D_hat - D_ref) / np.where(ok, D_ref, 1)  # only read where ``ok``
    out = {}
    for g, mask in (("ben", ~label), ("atk", label), ("all", np.ones_like(label))):
        use = ok & mask
        out[f"d_rel_err_{g}"] = float(rel[use].mean()) if use.any() else NAN
        out[f"d_n_{g}"] = int(use.sum())
        out[f"sat_frac_{g}"] = float(sat[mask].mean()) if mask.any() else NAN
    return out


def percentile_from_hist(hist, q: float) -> float:
    """Smallest value ``v`` with empirical CDF(v) >= q, from counts of the values 0..len-1."""
    hist = np.asarray(hist, dtype=np.int64)
    total = int(hist.sum())
    if total == 0:
        return NAN
    cum = np.cumsum(hist)
    # integer-safe ceil(q * total): the smallest rank whose share reaches q
    rank = max(int(np.ceil(q * total - 1e-9)), 1)
    return float(np.searchsorted(cum, rank, side="left"))


class SourceAccumulator:
    """Streaming F-component tallies over chunks of (window, source) records.

    Memory is O(max overestimation) for the CMS histogram, independent of the
    number of records, so 10^8-record files can be streamed in chunks.
    """

    def __init__(self, theta_f: int, label, is_cms: bool):
        self.theta_f = int(theta_f)
        self.label = np.asarray(label).astype(bool)
        self.is_cms = bool(is_cms)
        self.n_records = 0
        self.misses = 0
        self.n_light = {"atk": 0, "ben": 0}
        self.false_flags = {"atk": 0, "ben": 0}
        self.n_rec = {"atk": 0, "ben": 0}
        self.over_sum = {"atk": 0, "ben": 0}
        self.over_hist = {"atk": np.zeros(1, dtype=np.int64), "ben": np.zeros(1, dtype=np.int64)}

    def update(self, rec) -> None:
        if len(rec) == 0:
            return
        true = np.asarray(rec["true_count"]).astype(np.int64)
        flagged = np.asarray(rec["flagged"]).astype(bool)
        atk = self.label[np.asarray(rec["win"]).astype(np.int64)]
        light = true < self.theta_f
        self.n_records += len(rec)
        self.misses += int((~flagged & ~light).sum())
        over = np.asarray(rec["est"]).astype(np.int64) - true if self.is_cms else None
        for g, mask in (("atk", atk), ("ben", ~atk)):
            self.n_rec[g] += int(mask.sum())
            self.n_light[g] += int((mask & light).sum())
            self.false_flags[g] += int((mask & light & flagged).sum())
            if over is not None:
                o = over[mask]
                if len(o) == 0:
                    continue
                if o.min() < 0:
                    raise ValueError("CMS estimate below the true count")
                self.over_sum[g] += int(o.sum())
                h = np.bincount(o)
                cur = self.over_hist[g]
                if len(h) > len(cur):
                    cur = np.pad(cur, (0, len(h) - len(cur)))
                cur[: len(h)] += h
                self.over_hist[g] = cur

    def result(self) -> dict:
        n_atk_win = int(self.label.sum())
        out = {"n_records": self.n_records, "misses": self.misses}
        for g in ("all", "atk", "ben"):
            gs = ("atk", "ben") if g == "all" else (g,)
            n_light = sum(self.n_light[x] for x in gs)
            ff = sum(self.false_flags[x] for x in gs)
            out[f"n_light_{g}"] = n_light
            out[f"false_flags_{g}"] = ff
            out[f"ffr_{g}"] = _ratio(ff, n_light)
        out["false_flags_per_atk_win"] = _ratio(self.false_flags["atk"], n_atk_win)
        for g in ("ben", "atk"):
            if self.is_cms and self.n_rec[g]:
                out[f"overest_mean_{g}"] = self.over_sum[g] / self.n_rec[g]
                out[f"overest_p99_{g}"] = percentile_from_hist(self.over_hist[g], 0.99)
            else:
                out[f"overest_mean_{g}"] = NAN
                out[f"overest_p99_{g}"] = NAN
        return out
