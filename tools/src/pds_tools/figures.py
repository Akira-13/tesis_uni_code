"""Static figures for the thesis (Day 4): PDF + SVG (+ optional PNG). Figure text is Spanish.

Style: CBF = #257de0 (circle, solid), CMS = #f47230 (square, dash-dot), exact
detector = thin dark-gray dashed reference. Orange has < 3:1 contrast on white,
so identity is never color-only (markers + line styles + legend + direct labels
where they do not collide). Error bars are 95 % CIs over 10 seeds.

CLI::

    python -m pds_tools.figures --png-dir /tmp/figs_png
"""

from __future__ import annotations

import argparse
import csv
import math
from collections import namedtuple
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from scipy import stats as _st  # noqa: E402

from . import aggregate, runs  # noqa: E402

COLORS = {"cbf": "#257de0", "cms": "#f47230", "exact": "#4d4d4d"}
MARKERS = {"cbf": "o", "cms": "s"}
LINESTYLES = {"cbf": "-", "cms": "-.", "exact": "--"}
NAMES = {"cbf": "CBF", "cms": "CMS", "exact": "Exacto"}
GRID = "#e4e4e4"
INK = "#222222"
BUDGETS = runs.BUDGETS
B_LABELS = [f"{b // 1024}" for b in BUDGETS]
B_XLABEL = "Presupuesto de memoria B (KB)"
RATE_XLABEL = "Tasa de ataque (SYN/s)"
SWEEP = (("E4r100", 100), ("E4r300", 300), ("E4r1000", 1000), ("E4r3000", 3000),
         ("E4r10000", 10000), ("E4", 20000))
THETA_F = 3  # frequency threshold used by every calibration (T = 0.5, 1, 2 s)
FIG_W = 6.0  # inches, ~15 cm

Val = namedtuple("Val", "mean half n")


def style() -> None:
    plt.rcParams.update({
        "font.family": "sans-serif", "font.sans-serif": ["DejaVu Sans"],
        "font.size": 8, "axes.titlesize": 8.5, "axes.labelsize": 8,
        "xtick.labelsize": 7.5, "ytick.labelsize": 7.5, "legend.fontsize": 8,
        "axes.edgecolor": "#888888", "axes.linewidth": 0.7, "axes.labelcolor": INK,
        "text.color": INK, "xtick.color": INK, "ytick.color": INK,
        "axes.spines.top": False, "axes.spines.right": False,
        "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "axes.axisbelow": True,
        "lines.linewidth": 1.4, "lines.markersize": 5.5,
        "pdf.fonttype": 42, "svg.fonttype": "path", "savefig.bbox": "tight",
        "figure.dpi": 100,
    })


# ---- data access ---------------------------------------------------------------------


class Summary:
    def __init__(self, table: dict):
        self._t = table

    def get(self, scenario, T, structure, B, metric) -> Val | None:
        return self._t.get((scenario, str(T), structure, int(B), metric))


def load_summary(path) -> Summary:
    t = {}
    with Path(path).open(newline="") as f:
        for r in csv.DictReader(f):
            t[(r["scenario"], r["T"], r["structure"], int(r["B"]), r["metric"])] = Val(
                float(r["mean"]), float(r["ci_half"]), int(r["n"]))
    return Summary(t)


def load_geometry(runs_csv) -> dict:
    """``{(T, structure, B): (m, k, d, w)}`` from metrics_runs.csv."""
    g = {}
    for r in aggregate.read_rows(Path(runs_csv)):
        g[(r["T"], r["structure"], int(r["B"]))] = (int(r["m"]), int(r["k"]), int(r["d"]), int(r["w"]))
    return g


# ---- theory --------------------------------------------------------------------------


def pfp_cbf(theta: int, k: int, m: int, n: int) -> float:
    """False-positive probability of the threshold CBF (Kim et al.), as ``pds_cbf_pfp``.

    ``N = k n`` increments land on ``m`` counters; one counter reaches ``theta``
    with probability ``P(Binom(N, 1/m) >= theta)``; the query needs all ``k``.
    """
    if k == 0 or m == 0:
        return math.nan
    if theta == 0:
        return 1.0
    N = k * n
    if N < theta:
        return 0.0
    tail = 1.0 if m == 1 else float(_st.binom.sf(theta - 1, N, 1.0 / m))
    return tail**k


def pfp_cbf_inserted(theta: int, k: int, m: int, n: int) -> float:
    """Like :func:`pfp_cbf` for a source that is itself one of the ``n`` inserted.

    Kim's formula is for a key that was never inserted. The detector queries a
    source right after inserting it, so each of its ``k`` counters already holds
    1 and needs ``theta - 1`` more from the other ``k (n - 1)`` increments.
    """
    if k == 0 or m == 0:
        return math.nan
    if theta <= 1:
        return 1.0
    N = k * (n - 1)
    if N < theta - 1:
        return 0.0
    tail = 1.0 if m == 1 else float(_st.binom.sf(theta - 2, N, 1.0 / m))
    return tail**k


def saturation_rate(structure: str, m: int, k: int, w: int, T: float) -> float:
    """Attack rate (SYN/s, distinct sources) at which linear counting saturates.

    Distinct sources per window ~ rate * T. CBF: (m/k) ln m; CMS row: w ln w.
    """
    n = (m / k) * math.log(m) if structure == "cbf" else w * math.log(w)
    return n / T


# ---- plotting helpers ----------------------------------------------------------------


def _offset(structure: str) -> float:
    return {"cbf": -0.06, "cms": 0.06}.get(structure, 0.0)


def _bars(vals, floor=None):
    """Asymmetric yerr (2, n) from ``Val`` sequence; lower clipped at ``floor``."""
    mean = np.array([v.mean if v else np.nan for v in vals], dtype=float)
    half = np.array([v.half if v else np.nan for v in vals], dtype=float)
    half = np.where(np.isfinite(half), half, 0.0)
    lower = half if floor is None else np.minimum(half, np.maximum(mean - floor, 0.0))
    return mean, np.vstack([lower, half])


def _series(ax, x, vals, structure, scale=1.0, floor=None, jitter=0.0, label=None):
    mean, err = _bars(vals, floor=floor)
    mean, err = mean * scale, err * scale
    ax.errorbar(np.asarray(x, dtype=float) * (1 + jitter) if jitter and ax.get_xscale() == "log"
                else np.asarray(x, dtype=float) + jitter, mean, yerr=err,
                color=COLORS[structure], marker=MARKERS[structure], ls=LINESTYLES[structure],
                capsize=1.8, elinewidth=0.8, capthick=0.8, markeredgecolor="white",
                markeredgewidth=0.5, label=label)
    return mean


def _exact_line(ax, value):
    if value is not None and np.isfinite(value):
        ax.axhline(value, color=COLORS["exact"], ls=LINESTYLES["exact"], lw=0.8, zorder=1)


def _direct_labels(fig, ax, ends, min_gap_pt=9.0):
    """Label line ends (``{structure: (x, y)}``) unless two labels would collide."""
    fig.canvas.draw()
    pts = {s: ax.transData.transform(xy) for s, xy in ends.items() if np.all(np.isfinite(xy))}
    if len(pts) == 2:
        (a, b) = list(pts.values())
        if abs(a[1] - b[1]) * 72 / fig.dpi < min_gap_pt:
            return
    for s, xy in ends.items():
        if s in pts:
            ax.annotate(NAMES[s], xy, xytext=(5, 0), textcoords="offset points", va="center",
                        ha="left", fontsize=7.5, color=INK, annotation_clip=False,
                        bbox={"boxstyle": "square,pad=0.1", "fc": "white", "ec": "none"})


def _comma(ax, decimals: int) -> None:
    """Spanish decimal comma on the y tick labels."""
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(
        lambda v, _: f"{v:.{decimals}f}".replace(".", ",")))


def _legend_handles(extra=()):
    h = [Line2D([], [], color=COLORS[s], marker=MARKERS[s], ls=LINESTYLES[s], markeredgecolor="white",
                markeredgewidth=0.5, label=NAMES[s]) for s in ("cbf", "cms")]
    return h + list(extra)


def _padded_ylim(vals_lo, vals_hi, min_span=0.0, frac=0.15, lower=None, upper=None):
    lo, hi = np.nanmin(vals_lo), np.nanmax(vals_hi)
    span = max(hi - lo, min_span)
    pad = frac * span
    c = (hi + lo) / 2
    lo2, hi2 = c - span / 2 - pad, c + span / 2 + pad
    if lower is not None:
        lo2 = max(lo2, lower)
    if upper is not None:
        hi2 = min(hi2, upper)
    return lo2, hi2


def _title_fig(fig, handles):
    fig.legend(handles=handles, loc="outside lower center", ncol=len(handles), frameon=False,
               handlelength=2.6, columnspacing=1.6)


# ---- F1-F3: attack-rate sweep, one panel per B ----------------------------------------


def _fig_rate_sweep(S, G, metric, ylabel, yscale="linear", ylim=None, theory=False, linthresh=None,
                    yticks=None, ytick_labels=None):
    style()
    fig, axes = plt.subplots(2, 3, figsize=(FIG_W, 4.4), sharex=True, sharey=True, layout="constrained")
    flat = axes.ravel()
    rates = [r for _, r in SWEEP]
    T = "1"
    for ax, B in zip(flat, BUDGETS):
        ax.set_xscale("log")
        if yscale == "symlog":
            ax.set_yscale("symlog", linthresh=linthresh, linscale=0.45)
        elif yscale == "log":
            ax.set_yscale("log")
        ends = {}
        for st in ("cbf", "cms"):
            vals = [S.get(sc, T, st, B, metric) for sc, _ in SWEEP]
            mean = _series(ax, rates, vals, st, jitter=0.04 * (1 if st == "cms" else -1))
            ends[st] = (rates[-1] * (1.04 if st == "cms" else 0.96), mean[-1])
            if (T, st, B) in G:
                m, k, d, w = G[(T, st, B)]
                sat = saturation_rate(st, m, k, w, 1.0)
                ax.axvline(sat, color=COLORS[st], ls=":", lw=1.0, alpha=0.9, zorder=1)
        if theory and (T, "cbf", B) in G:
            m, k, _, _ = G[(T, "cbf", B)]
            xs = np.logspace(math.log10(70), math.log10(50000), 120)
            ax.plot(xs, [pfp_cbf(THETA_F, k, m, int(round(x))) for x in xs], color=INK, lw=0.9,
                    zorder=2)
            ax.plot(xs, [pfp_cbf_inserted(THETA_F, k, m, int(round(x))) for x in xs], color=INK,
                    lw=0.9, ls=(0, (4, 2)), zorder=2)
        ax.set_xlim(70, 6e4)
        if ylim:
            ax.set_ylim(*ylim)
        if yscale == "linear":
            _comma(ax, 1)
        ax.set_title(f"B = {B // 1024} KB", loc="left")
        ax.xaxis.set_major_locator(matplotlib.ticker.FixedLocator([100, 1000, 10000]))
        ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{int(v):,}".replace(",", " ")))
        ax.xaxis.set_minor_locator(matplotlib.ticker.NullLocator())
        if yticks is not None:
            ax.set_yticks(yticks)
            ax.set_yticklabels(ytick_labels)
            ax.yaxis.set_minor_locator(matplotlib.ticker.NullLocator())
        _direct_labels(fig, ax, ends)
    for ax in list(axes[1]) + [axes[0, 2]]:
        ax.set_xlabel(RATE_XLABEL)
    axes[0, 2].tick_params(labelbottom=True)
    fig.supylabel(ylabel, fontsize=8)
    leg = flat[5]
    leg.axis("off")
    extra = [Line2D([], [], color=COLORS["cbf"], ls=":", label="Saturación teórica CBF"),
             Line2D([], [], color=COLORS["cms"], ls=":", label="Saturación teórica CMS")]
    if theory:
        extra.append(Line2D([], [], color=INK, lw=0.9, label=r"$p_{fp}$ de Kim (origen no insertado)"))
        extra.append(Line2D([], [], color=INK, lw=0.9, ls=(0, (4, 2)),
                            label=r"$p_{fp}$ con el origen ya insertado"))
    leg.legend(handles=_legend_handles(extra), loc="center", frameon=False, handlelength=2.6)
    return fig


def fig_saturation(S, G):
    return _fig_rate_sweep(S, G, "sat_frac_atk", "Fracción de ventanas saturadas",
                           ylim=(-0.06, 1.08))


def fig_false_flags(S, G):
    return _fig_rate_sweep(S, G, "false_flags_per_atk_win", "Falsas marcas por ventana de ataque",
                           yscale="symlog", linthresh=1.0, ylim=(-0.3, 6e4),
                           yticks=[0, 1, 10, 100, 1000, 10000],
                           ytick_labels=["0", "1", "10", "100", "1 000", "10 000"])


def fig_false_flag_rate(S, G):
    return _fig_rate_sweep(S, G, "ffr_atk", "Fracción de orígenes con falsa marca",
                           yscale="symlog", linthresh=1e-4, ylim=(-3e-5, 1.5), theory=True,
                           yticks=[0, 1e-4, 1e-3, 1e-2, 1e-1, 1],
                           ytick_labels=["0", "$10^{-4}$", "$10^{-3}$", "$10^{-2}$", "$10^{-1}$", "1"])


# ---- categorical-B panels --------------------------------------------------------------


def _b_panel(fig, ax, S, scenario, T, metric, scale=1.0, floor=None, exact=True):
    x = np.arange(len(BUDGETS))
    ends = {}
    for st in ("cbf", "cms"):
        vals = [S.get(scenario, T, st, B, metric) for B in BUDGETS]
        mean = _series(ax, x, vals, st, scale=scale, floor=floor, jitter=_offset(st))
        ends[st] = (x[-1] + _offset(st), mean[-1])
    if exact:
        ex = S.get(scenario, T, "exact", 0, metric)
        _exact_line(ax, None if ex is None else ex.mean * scale)
    ax.set_xticks(x)
    ax.set_xticklabels(B_LABELS)
    ax.set_xlim(-0.45, len(BUDGETS) - 0.1 + 0.55)
    return ends


def fig_d_error(S, G=None):
    style()
    panels = [("E0", "d_rel_err_all", "E0: todas las ventanas"),
              ("E2", "d_rel_err_ben", "E2: ventanas benignas"),
              ("E2", "d_rel_err_atk", "E2: ventanas de ataque")]
    fig, axes = plt.subplots(1, 3, figsize=(FIG_W, 3.0), sharey=True, layout="constrained")
    for ax, (sc, metric, title) in zip(axes, panels):
        ax.set_yscale("log")
        ends = _b_panel(fig, ax, S, sc, "1", metric, scale=100.0, floor=3e-5, exact=False)
        ax.set_title(title, loc="left")
        ax.set_xlabel(B_XLABEL)
        ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(
            lambda v, _: f"{v:g}".replace(".", ",")))
        _direct_labels(fig, ax, ends)
    axes[0].set_ylabel(r"Error relativo medio de $\hat{D}$ (%)")
    axes[0].set_ylim(0.003, 10)
    _title_fig(fig, _legend_handles())
    return fig


def fig_detector(S, G=None):
    style()
    panels = [("E0", "fpr", "FPR en E0", "Tasa de falsos positivos"),
              ("E2", "tpr", "TPR en E2", "Sensibilidad (TPR)"),
              ("E2", "f1", "F1 en E2", "Medida F1"),
              ("E4", "tpr", "TPR en E4", "Sensibilidad (TPR)"),
              ("E4", "f1", "F1 en E4", "Medida F1")]
    fig, axes = plt.subplots(2, 3, figsize=(FIG_W, 4.4), layout="constrained")
    flat = axes.ravel()
    for ax, (sc, metric, title, ylabel) in zip(flat, panels):
        ends = _b_panel(fig, ax, S, sc, "1", metric)
        vals = [S.get(sc, "1", st, B, metric) for st in ("cbf", "cms") for B in BUDGETS]
        ex = S.get(sc, "1", "exact", 0, metric)
        lo = [v.mean - (v.half if np.isfinite(v.half) else 0) for v in vals if v] + ([ex.mean] if ex else [])
        hi = [v.mean + (v.half if np.isfinite(v.half) else 0) for v in vals if v] + ([ex.mean] if ex else [])
        ax.set_ylim(*_padded_ylim(lo, hi, min_span=0.02, lower=0.0))
        ticks = [t for t in ax.get_yticks() if t <= 1.0 + 1e-9]  # rates/F1 cannot exceed 1
        lim = ax.get_ylim()
        ax.set_yticks(ticks)
        ax.set_ylim(*lim)
        _comma(ax, 3)
        ax.set_title(title, loc="left")
        ax.set_ylabel(ylabel)
        if ax in axes[1]:
            ax.set_xlabel(B_XLABEL)
        _direct_labels(fig, ax, ends)
    leg = flat[5]
    leg.axis("off")
    ex_h = Line2D([], [], color=COLORS["exact"], ls="--", lw=0.8, label="Detector exacto")
    leg.legend(handles=_legend_handles([ex_h]), loc="center", frameon=False, handlelength=2.6)
    return fig


def fig_sensitivity(S, G=None):
    style()
    fig, axes = plt.subplots(1, 3, figsize=(FIG_W, 3.0), sharey=True, layout="constrained")
    for ax, T in zip(axes, ("0.5", "1", "2")):
        ends = _b_panel(fig, ax, S, "E4", T, "sat_frac_atk")
        ax.set_title(f"Ventana T = {T.replace('.', ',')} s", loc="left")
        ax.set_xlabel(B_XLABEL)
        ax.set_ylim(-0.06, 1.08)
        _comma(ax, 1)
        _direct_labels(fig, ax, ends)
    axes[0].set_ylabel("Fracción de ventanas saturadas")
    ex_h = Line2D([], [], color=COLORS["exact"], ls="--", lw=0.8, label="Detector exacto")
    _title_fig(fig, _legend_handles([ex_h]))
    return fig


# ---- output ----------------------------------------------------------------------------


def save(fig, outdir, name, png_dir=None) -> None:
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    for ext in ("pdf", "svg"):
        fig.savefig(outdir / f"{name}.{ext}")
    if png_dir is not None:
        Path(png_dir).mkdir(parents=True, exist_ok=True)
        fig.savefig(Path(png_dir) / f"{name}.png", dpi=200)
    plt.close(fig)


FIGURES = (
    ("f1_saturacion_vs_tasa", fig_saturation),
    ("f2_falsas_marcas_por_ventana", fig_false_flags),
    ("f3_tasa_falsa_marca_vs_pfp", fig_false_flag_rate),
    ("f4_error_D_vs_B", fig_d_error),
    ("f5_detector_vs_B", fig_detector),
    ("f6_sensibilidad_T", fig_sensitivity),
)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--summary", default="results/analysis/metrics_summary.csv")
    ap.add_argument("--runs", default="results/analysis/metrics_runs.csv")
    ap.add_argument("--outdir", default="results/analysis/figures")
    ap.add_argument("--png-dir", default=None)
    args = ap.parse_args(argv)
    S = load_summary(args.summary)
    G = load_geometry(args.runs)
    for name, fn in FIGURES:
        save(fn(S, G), args.outdir, name, args.png_dir)
        print("wrote", Path(args.outdir) / f"{name}.pdf")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
