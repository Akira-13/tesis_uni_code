"""Aggregation of per-run outputs into metrics_runs.csv, and the prune step."""

import csv
import json

import numpy as np
import pytest

from pds_tools import aggregate, runs
from pds_tools.metrics import SOURCES_DTYPE

T_US = 1_000_000
START = 1_000_000_000
N_WIN = 6


def _write_scenario(data, name="X", t0_win=2, with_t0=True, attack_rate=None):
    sc = data / "scenarios" / f"{name}_T1"
    sc.mkdir(parents=True)
    meta = {"T_us": T_US, "eval_interval_us": [START, START + N_WIN * T_US]}
    if with_t0:
        meta["t0_us"] = START + t0_win * T_US + 300_000
    if attack_rate is not None:
        meta["attack_synthetic"] = {"rate_syn_per_s": attack_rate}
    (sc / "meta.json").write_text(json.dumps(meta))
    label = [1 if (with_t0 and i >= t0_win) else 0 for i in range(N_WIN)]
    D = [2, 2, 3, 4, 4, 4]
    lines = ["idx,t_start_us,label,R,D,Fmax,n_attack_events"]
    for i in range(N_WIN):
        lines.append(f"{i},{START + i * T_US},{label[i]},5,{D[i]},1,0")
    (sc / "windows.csv").write_text("\n".join(lines) + "\n")
    (data / "calibration").mkdir(exist_ok=True)
    (data / "calibration" / "T1.json").write_text(json.dumps(
        {"theta_R": 5, "theta_f": 3, "theta_D": 3, "f_max": 20}))
    return label


def _write_run(data, results, run, alarm, recs, geom=None, d_hat=None):
    csv_p, bin_p, js_p = runs.output_paths(results, run)
    csv_p.parent.mkdir(parents=True, exist_ok=True)
    d_hat = d_hat if d_hat is not None else ["2.0", "2.0", "3.0", "4.0", "4.0", "4.0"]
    rows = ["idx,R,alarm_f,D_hat,saturated,alarm_d,alarm"]
    for i in range(N_WIN):
        rows.append(f"{i},5,{alarm[i]},{d_hat[i]},{1 if d_hat[i] == '' else 0},0,{alarm[i]}")
    csv_p.write_text("\n".join(rows) + "\n")
    arr = np.zeros(len(recs), dtype=SOURCES_DTYPE)
    for i, (w, s, t, f, e) in enumerate(recs):
        arr[i]["win"], arr[i]["src"], arr[i]["true_count"], arr[i]["flagged"], arr[i]["est"] = w, s, t, f, e
    bin_p.write_bytes(arr.tobytes())
    geom = geom or {"c": 5, "m": 100, "k": 2, "d": 0, "w": 0}
    js_p.write_text(json.dumps({"run": {}, "params": {}, "runner": geom}))


RECS = [(0, 1, 1, 0, 1), (2, 2, 4, 1, 4), (3, 3, 1, 1, 2), (3, 4, 2, 0, 2)]


def test_run_row_values(tmp_path):
    data, results = tmp_path / "data", tmp_path / "results"
    _write_scenario(data, attack_rate=500.0)
    run = runs.Run("X", "1", "cms", 1024, 3)
    _write_run(data, results, run, alarm=[0, 0, 0, 1, 1, 0], recs=RECS,
               geom={"c": 0, "m": 0, "k": 0, "d": 4, "w": 64})
    row = aggregate.run_row(data, results, run)
    assert (row["scenario"], row["T"], row["structure"], row["B"], row["seed"]) == ("X", "1", "cms", 1024, 3)
    assert (row["d"], row["w"]) == (4, 64)
    assert row["attack_rate_sps"] == 500.0
    assert row["n_windows"] == N_WIN and row["n_atk_windows"] == 4
    # label = [0,0,1,1,1,1]; alarms in windows 3,4 -> tp 2, fn 2, fp 0, tn 2
    assert (row["tp"], row["fn"], row["fp"], row["tn"]) == (2, 2, 0, 2)
    # t0 inside window 2; first alarm window 3 ends at START+4T; t0 = START+2.3T
    assert row["latency_s"] == pytest.approx(1.7)
    # light records: win0 src1 (ben), win3 src3 (atk, flagged), win3 src4 (atk)
    assert (row["n_light_ben"], row["n_light_atk"], row["false_flags_atk"]) == (1, 2, 1)
    assert row["false_flags_per_atk_win"] == pytest.approx(0.25)
    assert row["misses"] == 0 and row["n_records"] == 4
    assert row["overest_mean_atk"] == pytest.approx((0 + 1 + 0) / 3)


def test_run_row_e0_has_nan_latency_and_no_attack_rate(tmp_path):
    data, results = tmp_path / "data", tmp_path / "results"
    _write_scenario(data, with_t0=False)
    run = runs.Run("X", "1", "cbf", 1024, 0)
    _write_run(data, results, run, alarm=[0] * 6, recs=[])
    row = aggregate.run_row(data, results, run)
    assert np.isnan(row["latency_s"]) and np.isnan(row["attack_rate_sps"])
    assert row["n_atk_windows"] == 0 and row["fp"] == 0
    assert np.isnan(row["overest_mean_ben"])  # not a CMS run


def test_run_row_rejects_false_negatives(tmp_path):
    data, results = tmp_path / "data", tmp_path / "results"
    _write_scenario(data)
    run = runs.Run("X", "1", "cbf", 1024, 0)
    _write_run(data, results, run, alarm=[0] * 6, recs=[(0, 1, 5, 0, 0)])  # heavy, not flagged
    with pytest.raises(AssertionError, match="false negative"):
        aggregate.run_row(data, results, run)


def test_run_row_streams_in_chunks(tmp_path):
    data, results = tmp_path / "data", tmp_path / "results"
    _write_scenario(data)
    run = runs.Run("X", "1", "cms", 1024, 0)
    _write_run(data, results, run, alarm=[0] * 6, recs=RECS)
    a = aggregate.run_row(data, results, run, chunk=1)
    b = aggregate.run_row(data, results, run, chunk=1_000)
    for k in a:
        assert (a[k] == b[k]) or (isinstance(a[k], float) and np.isnan(a[k]) and np.isnan(b[k])), k


def _matrix_run(tmp_path):
    data, results = tmp_path / "data", tmp_path / "results"
    _write_scenario(data)
    ex = runs.Run("X", "1", "exact", 0, 0)
    cb = runs.Run("X", "1", "cbf", 1024, 0)
    for r in (ex, cb):
        _write_run(data, results, r, alarm=[0, 0, 1, 1, 1, 1], recs=RECS)
    return data, results, [ex, cb]


def test_aggregate_writes_csv_and_resumes_after_prune(tmp_path):
    data, results, matrix = _matrix_run(tmp_path)
    out = tmp_path / "analysis" / "metrics_runs.csv"
    aggregate.aggregate(data, results, matrix, out, jobs=1)
    rows = list(csv.DictReader(out.open()))
    assert [r["structure"] for r in rows] == ["exact", "cbf"]
    assert float(rows[1]["tpr"]) == 1.0
    # after pruning the bins, a second run reuses the cached rows
    aggregate.prune(results, out)
    aggregate.aggregate(data, results, matrix, out, jobs=1)
    assert len(list(csv.DictReader(out.open()))) == 2


def test_aggregate_fails_when_bin_missing_and_not_cached(tmp_path):
    data, results, matrix = _matrix_run(tmp_path)
    runs.output_paths(results, matrix[1])[1].unlink()
    with pytest.raises(FileNotFoundError):
        aggregate.aggregate(data, results, matrix, tmp_path / "m.csv", jobs=1)


def test_prune_deletes_only_verified_bins(tmp_path):
    data, results, matrix = _matrix_run(tmp_path)
    out = tmp_path / "m.csv"
    aggregate.aggregate(data, results, [matrix[0]], out, jobs=1)  # only exact is in the csv
    ex_bin = runs.output_paths(results, matrix[0])[1]
    cb_bin = runs.output_paths(results, matrix[1])[1]
    stats = aggregate.prune(results, out)
    assert not ex_bin.exists() and cb_bin.exists()  # cbf has no row -> kept
    assert stats["deleted"] == 1 and stats["bytes"] == 4 * 20
    assert runs.output_paths(results, matrix[0])[0].exists()  # window csv kept


def test_prune_keeps_bin_with_mismatching_record_count(tmp_path):
    data, results, matrix = _matrix_run(tmp_path)
    out = tmp_path / "m.csv"
    aggregate.aggregate(data, results, matrix, out, jobs=1)
    cb_bin = runs.output_paths(results, matrix[1])[1]
    cb_bin.write_bytes(cb_bin.read_bytes() + b"\0" * 20)  # one extra record
    stats = aggregate.prune(results, out)
    assert cb_bin.exists() and stats["kept_mismatch"] == 1
