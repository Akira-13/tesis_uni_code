"""Aggregate every run into one row of ``results/analysis/metrics_runs.csv`` (Day 4).

Per run, the window CSV is compared with the scenario labels and the
(window, source) records are streamed in chunks (see :mod:`pds_tools.metrics`
for the metric definitions). Rows already present in the output CSV are reused,
so aggregation is resumable and still works after :func:`prune` has deleted the
large ``*.bin`` files.

``prune`` deletes ``<stem>.bin`` only for runs that have a row whose
``n_records`` equals the file size / 20; window CSVs and run JSONs are kept.

CLI::

    python -m pds_tools.aggregate --jobs 6
    python -m pds_tools.aggregate --prune
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from . import metrics, runs

KEY_COLUMNS = ("scenario", "T", "structure", "B", "seed")
PARAM_COLUMNS = ("c", "m", "k", "d", "w")
INFO_COLUMNS = ("attack_rate_sps", "n_windows", "n_atk_windows")
DEFAULT_CHUNK = 500_000  # records (10 MB) per chunk


def run_row(data: Path, results: Path, run: runs.Run, chunk: int = DEFAULT_CHUNK) -> dict:
    data, results = Path(data), Path(results)
    params = runs.load_params(data, run.scenario, run.T)
    sc_dir = data / "scenarios" / run.group
    meta = json.loads((sc_dir / "meta.json").read_text())
    ref = runs.read_reference_windows(sc_dir / "windows.csv")
    csv_p, bin_p, js_p = runs.output_paths(results, run)
    geom = json.loads(js_p.read_text())["runner"]
    w = runs.read_windows_csv(csv_p)
    label = np.asarray(ref["label"]).astype(bool)
    if len(w["alarm"]) != len(label):
        raise ValueError(f"{run}: {len(w['alarm'])} windows, expected {len(label)}")

    row: dict = {
        "scenario": run.scenario, "T": run.T, "structure": run.structure,
        "B": run.budget, "seed": run.seed,
        **{k: int(geom.get(k, 0)) for k in PARAM_COLUMNS},
        "attack_rate_sps": float(meta.get("attack_synthetic", {}).get("rate_syn_per_s", metrics.NAN)),
        "n_windows": len(label), "n_atk_windows": int(label.sum()),
    }
    row.update(metrics.detection_counts(label, w["alarm"]))
    row["latency_s"] = metrics.detection_latency(
        w["alarm"], ref["t_start_us"], params.T_us, meta.get("t0_us"))
    row.update(metrics.alarm_attribution(label, w["alarm"], w["alarm_f"], w["alarm_d"]))
    row.update(metrics.d_metrics(label, w["saturated"], w["D_hat"], ref["D"]))

    acc = metrics.SourceAccumulator(params.theta_f, label, is_cms=run.structure == "cms")
    size = bin_p.stat().st_size
    if size % metrics.SOURCES_DTYPE.itemsize:
        raise ValueError(f"{bin_p}: size not a multiple of 20")
    with open(bin_p, "rb") as f:
        while True:
            rec = np.fromfile(f, dtype=metrics.SOURCES_DTYPE, count=chunk)
            if len(rec) == 0:
                break
            acc.update(rec)
            del rec
        try:  # do not let the page cache of a 1 GB read crowd out the rest
            os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        except (AttributeError, OSError):
            pass
    src = acc.result()
    assert src["n_records"] * 20 == size
    assert src["misses"] == 0, (
        f"{run}: {src['misses']} false negative(s): heavy sources not flagged")
    row.update(src)
    return row


def _task(args) -> dict:
    return run_row(*args)


def _key(r) -> tuple:
    if isinstance(r, runs.Run):
        return (r.scenario, r.T, r.structure, int(r.budget), int(r.seed))
    return (r["scenario"], r["T"], r["structure"], int(r["B"]), int(r["seed"]))


def read_rows(path: Path) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    out = []
    with path.open(newline="") as f:
        for r in csv.DictReader(f):
            out.append({k: (v if k in ("scenario", "T", "structure") else float(v)) for k, v in r.items()})
    return out


def write_rows(path: Path, rows: list[dict]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = list(rows[0].keys()) if rows else []
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=cols)
        wr.writeheader()
        for r in rows:
            wr.writerow(r)
    tmp.replace(path)


def aggregate(data, results, matrix, out_csv, jobs: int = 4, force: bool = False,
              chunk: int = DEFAULT_CHUNK, log=print) -> list[dict]:
    """Compute (or reuse) one row per run of ``matrix``; write ``out_csv``."""
    data, results, out_csv = Path(data), Path(results), Path(out_csv)
    cached = {} if force else {_key(r): r for r in read_rows(out_csv)}
    todo = [r for r in matrix if _key(r) not in cached]
    for r in todo:  # fail early, before spending time on the others
        if not runs.is_done(results, r):
            raise FileNotFoundError(f"{r}: outputs missing and no cached row")
    log(f"{len(matrix)} runs, {len(matrix) - len(todo)} cached, {len(todo)} to aggregate")
    fresh: dict = {}
    t0 = time.monotonic()
    jobs = max(1, min(jobs, 8))
    work = [(data, results, r, chunk) for r in todo]
    if jobs == 1 or len(work) <= 1:
        results_iter = map(_task, work)
        ex = None
    else:
        ex = ProcessPoolExecutor(max_workers=jobs)
        results_iter = ex.map(_task, work, chunksize=1)
    try:
        for i, row in enumerate(results_iter, 1):
            fresh[_key(row)] = row
            if i % 25 == 0 or i == len(work):
                log(f"  {i}/{len(work)} ({time.monotonic() - t0:.0f}s)")
    finally:
        if ex is not None:
            ex.shutdown()
    rows = [fresh.get(_key(r)) or cached[_key(r)] for r in matrix]
    write_rows(out_csv, rows)
    return rows


def prune(results, metrics_csv, log=print) -> dict:
    """Delete ``*.bin`` of runs whose row matches the file's record count."""
    results = Path(results)
    stats = {"deleted": 0, "bytes": 0, "kept_mismatch": 0, "kept_no_row": 0, "already_gone": 0}
    rows = {_key(r): r for r in read_rows(Path(metrics_csv))}
    seen = set()
    for r in rows.values():
        run = runs.Run(r["scenario"], r["T"], r["structure"], int(r["B"]), int(r["seed"]))
        _, bin_p, _ = runs.output_paths(results, run)
        seen.add(bin_p)
        if not bin_p.exists():
            stats["already_gone"] += 1
            continue
        size = bin_p.stat().st_size
        if size != int(r["n_records"]) * metrics.SOURCES_DTYPE.itemsize:
            stats["kept_mismatch"] += 1
            log(f"kept (record-count mismatch): {bin_p}")
            continue
        bin_p.unlink()
        stats["deleted"] += 1
        stats["bytes"] += size
    stats["kept_no_row"] = sum(1 for p in results.glob("*/*.bin") if p not in seen)
    return stats


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", default="data")
    ap.add_argument("--results", default="results")
    ap.add_argument("--out", default="results/analysis/metrics_runs.csv")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--force", action="store_true", help="recompute rows even if cached")
    ap.add_argument("--prune", action="store_true", help="delete verified sources.bin and exit")
    ap.add_argument("--scenarios", nargs="+", default=list(runs.SCENARIOS + runs.E4_SCENARIOS))
    args = ap.parse_args(argv)
    if args.prune:
        st = prune(args.results, args.out)
        print(f"prune: deleted {st['deleted']} bins, reclaimed {st['bytes'] / 2**30:.2f} GiB; "
              f"kept (mismatch) {st['kept_mismatch']}, (no row) {st['kept_no_row']}, "
              f"already gone {st['already_gone']}")
        return 1 if st["kept_mismatch"] else 0
    matrix = runs.build_matrix(args.scenarios)
    aggregate(args.data, args.results, matrix, args.out, args.jobs, args.force)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
