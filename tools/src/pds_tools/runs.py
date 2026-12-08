"""Experiment matrix: build the run list, drive ``pds_run`` and validate it.

One run = (scenario, T, structure, B, seed). The C runner (``runner/``)
streams ``events.bin`` through one detector configuration and writes, per
run, under ``results/<scenario>_T<T>/``:

* ``<stem>.csv``   one row per window (idx, R, alarm_f, D_hat, saturated,
  alarm_d, alarm); ``D_hat`` is empty when the structure is saturated,
* ``<stem>.bin``   per-(window, distinct source) records, 20 bytes
  little-endian (see :data:`SOURCES_DTYPE` and ``runner/output.h``),
* ``<stem>.json``  run descriptor, resolved parameters and the runner's
  geometry/throughput line. It is written last, so its presence marks a
  completed run (partial outputs are ``*.tmp`` and never count).

``stem`` is ``<structure>_B<bytes>_s<seed>``; the exact reference detector
(no budget or seed dependence) is run once per (scenario, T) as ``exact``.

Runs are independent, resumable and executed with bounded parallelism, each
under a hard memory cap (``systemd-run --scope`` or ``prlimit``).

CLI::

    python -m pds_tools.runs --jobs 8
    python -m pds_tools.runs --validate-only
"""

from __future__ import annotations

import argparse
import io
import json
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

SCENARIOS = ("E0", "E2")
T_VALUES = (1, 0.5, 2)
# E4: synthetic random-source SYN flood (provisional stand-in for a lab trace).
# The rate sweep (SYN/s in the name) is run at T = 1 s only.
SWEEP_RATES = (100, 300, 1000, 3000, 10000)
SWEEP_SCENARIOS = tuple(f"E4r{r}" for r in SWEEP_RATES)
SWEEP_T_VALUES = (1,)
E4_SCENARIOS = ("E4",) + SWEEP_SCENARIOS
STRUCTURES = ("cbf", "cms")
BUDGETS = (1024, 2048, 4096, 8192, 16384)
SEEDS = tuple(range(10))

# Layout of the per-(window, source) records written by pds_run.
SOURCES_DTYPE = np.dtype(
    [
        ("win", "<u4"),
        ("src", "<u4"),
        ("true_count", "<u4"),
        ("flagged", "u1"),
        ("pad", "V3"),
        ("est", "<u4"),
    ]
)
assert SOURCES_DTYPE.itemsize == 20


def scenario_Ts(scenario: str) -> tuple:
    """Default window lengths (seconds) of a scenario."""
    return SWEEP_T_VALUES if scenario in SWEEP_SCENARIOS else T_VALUES


def t_tag(T) -> str:
    """Directory/file tag of a window length in seconds (``1``, ``0.5``, ``2``)."""
    return f"{float(T):g}"


@dataclass(frozen=True)
class Run:
    scenario: str
    T: str  # tag, see t_tag
    structure: str  # cbf | cms | exact
    budget: int  # bytes; 0 for exact
    seed: int  # 0 for exact

    @property
    def stem(self) -> str:
        if self.structure == "exact":
            return "exact"
        return f"{self.structure}_B{self.budget}_s{self.seed}"

    @property
    def group(self) -> str:
        return f"{self.scenario}_T{self.T}"


def build_matrix(
    scenarios=SCENARIOS,
    Ts=None,
    structures=STRUCTURES,
    budgets=BUDGETS,
    seeds=SEEDS,
    with_exact: bool = True,
) -> list[Run]:
    """Run list; ``Ts=None`` uses each scenario's own window lengths."""
    out: list[Run] = []
    for s in scenarios:
        for T in (scenario_Ts(s) if Ts is None else Ts):
            tag = t_tag(T)
            if with_exact:
                out.append(Run(s, tag, "exact", 0, 0))
            for st in structures:
                for b in budgets:
                    for seed in seeds:
                        out.append(Run(s, tag, st, int(b), int(seed)))
    return out


def output_paths(results: Path, run: Run) -> tuple[Path, Path, Path]:
    d = Path(results) / run.group
    return d / f"{run.stem}.csv", d / f"{run.stem}.bin", d / f"{run.stem}.json"


def is_done(results: Path, run: Run) -> bool:
    return all(p.exists() for p in output_paths(results, run))


def pending(matrix: list[Run], results: Path) -> list[Run]:
    return [r for r in matrix if not is_done(results, r)]


# ---- parameters and runner arguments -------------------------------------------------


@dataclass(frozen=True)
class Params:
    events: Path
    eval_start: int
    eval_end: int
    T_us: int
    theta_R: int
    theta_f: int
    theta_D: int
    f_max: int


def load_params(data: Path, scenario: str, T: str) -> Params:
    data = Path(data)
    sc_dir = data / "scenarios" / f"{scenario}_T{T}"
    meta = json.loads((sc_dir / "meta.json").read_text())
    cal = json.loads((data / "calibration" / f"T{T}.json").read_text())
    start, end = meta["eval_interval_us"]
    return Params(
        events=sc_dir / "events.bin",
        eval_start=int(start),
        eval_end=int(end),
        T_us=int(meta["T_us"]),
        theta_R=int(cal["theta_R"]),
        theta_f=int(cal["theta_f"]),
        theta_D=int(cal["theta_D"]),
        f_max=int(cal["f_max"]),
    )


def runner_args(run: Run, p: Params, runner, out_csv, out_bin) -> list[str]:
    return [
        str(runner),
        "--events", str(p.events),
        "--eval-start-us", str(p.eval_start),
        "--eval-end-us", str(p.eval_end),
        "--T-us", str(p.T_us),
        "--structure", run.structure,
        "--budget", str(run.budget),
        "--seed", str(run.seed),
        "--theta-R", str(p.theta_R),
        "--theta-f", str(p.theta_f),
        "--theta-D", str(p.theta_D),
        "--f-max", str(p.f_max),
        "--out-windows", str(out_csv),
        "--out-sources", str(out_bin),
    ]


def wrap_with_memory_cap(cmd: list[str], cap: str, have_systemd: bool | None = None) -> list[str]:
    """Prefix ``cmd`` with a hard memory limit (no swap)."""
    if have_systemd is None:
        have_systemd = shutil.which("systemd-run") is not None
    if have_systemd:
        return [
            "systemd-run", "--user", "--scope", "-q",
            "-p", f"MemoryMax={cap}", "-p", "MemorySwapMax=0",
            *cmd,
        ]
    return ["prlimit", f"--as={_cap_bytes(cap)}", *cmd]


def _cap_bytes(cap: str) -> int:
    mult = {"K": 1 << 10, "M": 1 << 20, "G": 1 << 30}
    return int(cap[:-1]) * mult[cap[-1].upper()] if cap[-1].upper() in mult else int(cap)


# ---- execution -----------------------------------------------------------------------


def execute(run: Run, data: Path, results: Path, runner: Path, mem_cap: str) -> dict:
    """Run one job; outputs appear atomically (``.tmp`` then rename)."""
    params = load_params(data, run.scenario, run.T)
    csv, binf, js = output_paths(results, run)
    csv.parent.mkdir(parents=True, exist_ok=True)
    tmp_csv, tmp_bin, tmp_js = (p.with_name(p.name + ".tmp") for p in (csv, binf, js))
    cmd = wrap_with_memory_cap(runner_args(run, params, runner, tmp_csv, tmp_bin), mem_cap)
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        for p in (tmp_csv, tmp_bin):
            p.unlink(missing_ok=True)
        raise RuntimeError(f"{run}: exit {proc.returncode}: {proc.stderr.strip()[-500:]}")
    info = json.loads(proc.stderr.strip().splitlines()[-1])
    desc = {
        "run": asdict(run),
        "params": {k: (str(v) if isinstance(v, Path) else v) for k, v in asdict(params).items()},
        "runner": info,
    }
    tmp_js.write_text(json.dumps(desc, indent=1))
    tmp_csv.rename(csv)
    tmp_bin.rename(binf)
    tmp_js.rename(js)  # completion marker, last
    return desc


def run_matrix(matrix, data, results, runner, jobs=8, mem_cap="1G", log=print) -> list[str]:
    """Run every pending job with at most ``jobs`` in flight; returns errors."""
    todo = pending(matrix, results)
    log(f"{len(matrix)} runs in matrix, {len(todo)} pending")
    errors: list[str] = []
    done = 0
    t0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=jobs) as ex:
        futs = {ex.submit(execute, r, data, results, runner, mem_cap): r for r in todo}
        for f in as_completed(futs):
            done += 1
            try:
                f.result()
            except Exception as e:  # keep going; report at the end
                errors.append(str(e))
            if done % 50 == 0 or done == len(todo):
                log(f"  {done}/{len(todo)} done ({time.monotonic() - t0:.0f}s)")
    return errors


# ---- readers -------------------------------------------------------------------------


def read_windows_csv(path) -> dict[str, np.ndarray]:
    """Runner windows CSV as arrays; an empty ``D_hat`` becomes NaN."""
    text = Path(path).read_text().replace(",,", ",nan,")
    rows = np.loadtxt(io.StringIO(text), delimiter=",", skiprows=1, ndmin=2)
    names = ["idx", "R", "alarm_f", "D_hat", "saturated", "alarm_d", "alarm"]
    out = {n: rows[:, i] for i, n in enumerate(names)}
    for n in names:
        if n != "D_hat":
            out[n] = out[n].astype(np.int64)
    return out


def read_reference_windows(path) -> dict[str, np.ndarray]:
    """``windows.csv`` of a scenario: idx,t_start_us,label,R,D,Fmax,n_attack_events."""
    rows = np.loadtxt(Path(path), delimiter=",", skiprows=1, dtype=np.int64, ndmin=2)
    names = ["idx", "t_start_us", "label", "R", "D", "Fmax", "n_attack_events"]
    return {n: rows[:, i] for i, n in enumerate(names)}


def read_sources(path) -> np.ndarray:
    return np.fromfile(path, dtype=SOURCES_DTYPE)


def count_rows(path) -> int:
    with open(path, "rb") as f:
        return max(sum(1 for _ in f) - 1, 0)


# ---- validation ----------------------------------------------------------------------


def compare_exact(ref: dict, exact: dict, theta_f: int) -> list[str]:
    """Mismatches between the exact detector and the scenario ground truth."""
    if len(ref["R"]) != len(exact["R"]):
        return [f"windows: {len(exact['R'])} rows, expected {len(ref['R'])}"]
    errs = []
    n = int((np.asarray(ref["R"]) != np.asarray(exact["R"])).sum())
    if n:
        errs.append(f"R differs in {n} windows")
    D = np.asarray(ref["D"], dtype=float)
    n = int((~np.isclose(D, exact["D_hat"], rtol=0, atol=1e-6)).sum())
    if n:
        errs.append(f"D differs in {n} windows")
    want = (np.asarray(ref["Fmax"]) >= theta_f).astype(int)
    n = int((want != np.asarray(exact["alarm_f"]).astype(int)).sum())
    if n:
        errs.append(f"alarm_f != (Fmax >= theta_f) in {n} windows")
    if np.asarray(exact["saturated"]).any():
        errs.append("exact run reports saturated windows")
    return errs


def validate_group(data: Path, results: Path, scenario: str, T: str, matrix=None) -> list[str]:
    """Check one (scenario, T): exact run vs ground truth, row counts, heavy list."""
    data, results = Path(data), Path(results)
    p = load_params(data, scenario, T)
    sc_dir = data / "scenarios" / f"{scenario}_T{T}"
    ref = read_reference_windows(sc_dir / "windows.csv")
    n_ref = len(ref["R"])
    errs: list[str] = []
    group = f"{scenario}_T{T}"

    ex = Run(scenario, T, "exact", 0, 0)
    if not is_done(results, ex):
        return [f"{group}: exact run missing"]
    ex_csv, ex_bin, _ = output_paths(results, ex)
    errs += [f"{group}: {e}" for e in compare_exact(ref, read_windows_csv(ex_csv), p.theta_f)]

    # Exact flagged sources must be exactly the heavy list of the scenario.
    src = read_sources(ex_bin)
    got = src[src["flagged"] == 1]
    heavy = np.fromfile(sc_dir / "heavy.bin", dtype=[("win", "<u4"), ("src", "<u4"), ("count", "<u4")])
    ok = len(got) == len(heavy) and set(
        zip(got["win"].tolist(), got["src"].tolist(), got["true_count"].tolist())
    ) == set(zip(heavy["win"].tolist(), heavy["src"].tolist(), heavy["count"].tolist()))
    if not ok:
        errs.append(f"{group}: exact flagged sources differ from heavy.bin ({len(got)} vs {len(heavy)})")

    for r in matrix if matrix is not None else build_matrix([scenario], [T]):
        if r.group != group or not is_done(results, r):
            continue
        csv, binf, _ = output_paths(results, r)
        n = count_rows(csv)
        if n != n_ref:
            errs.append(f"{group}/{r.stem}: {n} windows, expected {n_ref}")
        if binf.stat().st_size % SOURCES_DTYPE.itemsize:
            errs.append(f"{group}/{r.stem}: sources file size not a multiple of 20")
    return errs


def validate_all(data, results, scenarios=SCENARIOS, Ts=None) -> list[str]:
    errs: list[str] = []
    for s in scenarios:
        for T in (scenario_Ts(s) if Ts is None else Ts):
            errs += validate_group(data, results, s, t_tag(T))
    return errs


# ---- CLI -----------------------------------------------------------------------------


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", default="data")
    ap.add_argument("--results", default="results")
    ap.add_argument("--runner", default="build/host-runner/pds_run")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--mem-cap", default="1G", help="hard memory cap per job")
    ap.add_argument("--scenarios", nargs="+", default=list(SCENARIOS))
    ap.add_argument("--T", nargs="+", type=float, default=None,
                    help="window lengths for every selected scenario "
                         "(default: each scenario's own, see scenario_Ts)")
    ap.add_argument("--seeds", type=int, default=len(SEEDS), help="seeds 0..N-1")
    ap.add_argument("--validate-only", action="store_true")
    args = ap.parse_args(argv)
    args.jobs = max(1, min(args.jobs, 8))  # never exceed the memory-safe bound

    data, results = Path(args.data), Path(args.results)
    errors: list[str] = []
    if not args.validate_only:
        matrix = build_matrix(args.scenarios, args.T, seeds=range(args.seeds))
        t0 = time.monotonic()
        errors += run_matrix(matrix, data, results, Path(args.runner), args.jobs, args.mem_cap)
        print(f"matrix wall time: {time.monotonic() - t0:.1f}s")
    v = validate_all(data, results, args.scenarios, args.T)
    print("validation:", "OK" if not v else f"{len(v)} problems")
    for e in v + errors:
        print("  ", e, file=sys.stderr)
    return 1 if (errors or v) else 0


if __name__ == "__main__":
    raise SystemExit(main())
