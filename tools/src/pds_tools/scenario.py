"""Scenario construction: background + (optionally) a compacted attack.

Pipeline (all timestamps are integer microseconds)::

    benign events --split at t_first + (t_last - t_first)/2-->
        first half  : calibration only (see ``calibrate``)
        second half : evaluation background for every scenario
    attack events --keep dst == victim--> --compact_active_stretches--> insert at t0

* **Background**: all benign pure SYNs of the second half, whatever their
  destination (as if every one went to the victim).
* **Victim**: by default the destination receiving the most SYNs in the attack
  trace (``--victim auto``); ``--victim all`` keeps every SYN of the trace
  (DDoS-SYN_Flood hits four hosts, so "auto" keeps only ~34 % of it).
* **Active stretches**: the capture has long idle gaps. The attack is cut
  into ``T_ext = 1 s`` windows aligned to its first event, empty windows are
  dropped and the rest are concatenated back to back keeping the offset
  inside each window: ``new_t = rank(window) * T_ext + offset``.
* **Insertion**: the compacted attack starts at ``t0`` (default
  ``eval_start + 3600 s``), which must lie on the evaluation window grid
  (``(t0 - eval_start) % T == 0``) and the whole attack must fit inside the
  evaluation interval.
* **Windowing**: disjoint windows of ``T`` aligned to ``eval_start`` cover
  the whole evaluation half, empty ones included. Label = 1 iff the window
  holds at least one attack event.

Output directory ``data/scenarios/<name>_T<T>/``:

``events.bin``
    ``SCENARIO_DTYPE`` records sorted by ``t_us`` (stable; background first
    on timestamp ties). 16 bytes, little-endian, natural alignment::

        offset 0   int64  t_us       microseconds (absolute epoch time)
        offset 8   uint32 src        IPv4 source, host-order integer
        offset 12  uint8  is_attack  1 = injected attack event, 0 = background
        offset 13  uint8  pad[3]     zero

    Equivalent C: ``struct { int64_t t_us; uint32_t src; uint8_t is_attack; uint8_t pad[3]; }``.
``windows.csv``
    ``idx,t_start_us,label,R,D,Fmax,n_attack_events`` for every window.
``heavy.bin``
    ``HEAVY_DTYPE`` records ``(uint32 win, uint32 src, uint32 count)`` (12 B,
    little-endian) sorted by (win, src): every source with exact count
    ``>= theta_f`` in that window (all events, background and attack).
``attack_sources.bin``
    Same record type: attack sources per attack window with their number of
    attack events.
``meta.json``
    Everything needed to interpret the above.

CLI::

    python -m pds_tools.scenario --name E2 --T 1 \
        --benign data/interim/benign_events.bin \
        --attack data/interim/ddos_events.bin
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import numpy as np

from . import calibrate as cal
from . import events as ev
from . import windows as win

US = 1_000_000
SCENARIO_DTYPE = np.dtype(
    [("t_us", "<i8"), ("src", "<u4"), ("is_attack", "u1"), ("pad", "u1", (3,))]
)
T_EXT_US = US  # extraction window for active-stretch compaction
DEFAULT_T0_OFFSET_S = 3600


def compact_active_stretches(t: np.ndarray, T_ext_us: int = T_EXT_US):
    """Drop empty ``T_ext`` windows and concatenate the rest back to back.

    Windows are aligned to the first event. Returns ``(new_t, n_windows_kept)``
    with ``new_t`` starting at 0 and
    ``new_t = rank_of_window * T_ext + offset_within_window``.
    """
    t = np.asarray(t, dtype=np.int64)
    n = len(t)
    if n == 0:
        return t.copy(), 0
    if np.any(t[1:] < t[:-1]):
        raise ValueError("events must be sorted by time")
    rel = t - t[0]
    w = rel // T_ext_us
    rel -= w * T_ext_us  # offset inside the window
    rank = np.zeros(n, dtype=np.int64)
    np.cumsum(w[1:] != w[:-1], out=rank[1:])
    kept = int(rank[-1]) + 1
    rank *= T_ext_us
    rank += rel
    return rank, kept


def merge_events(bg_t, bg_src, at_t, at_src):
    """Merge two time-sorted streams in O(n); background first on ties."""
    nb, na = len(bg_t), len(at_t)
    n = nb + na
    t = np.empty(n, dtype=np.int64)
    src = np.empty(n, dtype=np.uint32)
    atk = np.zeros(n, dtype=np.uint8)
    pos_b = np.arange(nb) + np.searchsorted(at_t, bg_t, side="left")
    pos_a = np.arange(na) + np.searchsorted(bg_t, at_t, side="right")
    t[pos_b], src[pos_b] = bg_t, bg_src
    t[pos_a], src[pos_a], atk[pos_a] = at_t, at_src, 1
    return t, src, atk


def insert_attack(bg_t, bg_src, att_t_compact, att_src, *, eval_start, t0_us, T_us, eval_end):
    """Shift the compacted attack to ``t0_us`` and merge it into the background."""
    if t0_us < eval_start:
        raise ValueError("t0 before the start of the evaluation interval")
    if (t0_us - eval_start) % T_us != 0:
        raise ValueError("t0 must lie on the evaluation window grid")
    if len(att_t_compact) and t0_us + int(att_t_compact[-1]) >= eval_end:
        raise ValueError("compacted attack does not fit inside the evaluation interval")
    return merge_events(bg_t, bg_src, np.asarray(att_t_compact, dtype=np.int64) + t0_us, att_src)


def build_scenario(
    bg_t, bg_src, *, eval_start, eval_end, T_us, theta_f,
    att_t_compact=None, att_src=None, t0_us=None,
) -> dict:
    """Build events, exact per-window truth and side tables for one scenario."""
    n_windows = win.n_windows_for(eval_start, eval_end, T_us)
    if att_t_compact is None:
        t = np.asarray(bg_t, dtype=np.int64)
        src = np.asarray(bg_src, dtype=np.uint32)
        atk = np.zeros(len(t), dtype=np.uint8)
    else:
        t, src, atk = insert_attack(
            bg_t, bg_src, att_t_compact, att_src,
            eval_start=eval_start, t0_us=t0_us, T_us=T_us, eval_end=eval_end,
        )
    stats = win.window_stats(t, src, eval_start, n_windows, T_us, is_attack=atk)
    rec = np.zeros(len(t), dtype=SCENARIO_DTYPE)
    rec["t_us"], rec["src"], rec["is_attack"] = t, src, atk
    return {
        "events": rec,
        "stats": stats,
        "n_windows": n_windows,
        "n_attack_windows": int(stats.label.sum()),
        "heavy": win.heavy_sources(stats, theta_f),
        "attack_sources": win.attack_sources(stats),
    }


def victim_of(events: np.ndarray, chunk: int = 4_000_000):
    """Most-targeted destination: ``(dst_u32, syn_count, total)``, chunked."""
    from collections import Counter

    c: Counter = Counter()
    for i in range(0, len(events), chunk):
        u, n = np.unique(np.asarray(events["dst"][i:i + chunk]), return_counts=True)
        c.update(dict(zip(u.tolist(), n.tolist())))
    dst, count = c.most_common(1)[0]
    return int(dst), int(count), len(events)


def select_attack_events(raw: np.ndarray, victim: str = "auto"):
    """Pick the attack events and sort them by time.

    ``victim``: ``"auto"`` keeps SYNs to the most-targeted destination,
    ``"all"`` keeps every SYN of the trace (needed when the capture targets
    several hosts), anything else is an IPv4 address. Returns
    ``(events, victim_u32 | None, victim_syn_count, total_syns)``.
    """
    total = len(raw)
    if victim == "all":
        sel, v, count = raw, None, total
    else:
        if victim == "auto":
            v, count, _ = victim_of(raw)
        else:
            v = ev.ip_to_u32(victim)
            count = None
        sel = raw[np.asarray(raw["dst"]) == v]
        count = len(sel)
    if len(sel) > 1 and np.any(sel["t_us"][1:] < sel["t_us"][:-1]):
        sel = sel[np.argsort(sel["t_us"], kind="stable")]
    return sel, v, count, total


def attack_synthetic_block(attack_path):
    """``synthetic`` block of the attack file's JSON sidecar, or ``None``.

    Present only for generated attacks (``synth_events``); it carries the
    generator parameters, including the seed, into ``meta.json``.
    """
    side = Path(str(attack_path) + ".json")
    if not side.exists():
        return None
    return json.loads(side.read_text()).get("synthetic")


def write_scenario(out_dir, built: dict, meta: dict) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    built["events"].tofile(out / "events.bin")
    built["heavy"].tofile(out / "heavy.bin")
    built["attack_sources"].tofile(out / "attack_sources.bin")
    st = built["stats"]
    with open(out / "windows.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["idx", "t_start_us", "label", "R", "D", "Fmax", "n_attack_events"])
        lab = st.label
        for i in range(st.n_windows):
            w.writerow([i, st.start + i * st.T_us, int(lab[i]), int(st.R[i]),
                        int(st.D[i]), int(st.Fmax[i]), int(st.n_attack[i])])
    (out / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")


def _load_sorted(path) -> np.ndarray:
    arr = ev.read_events(path)
    t = arr["t_us"]
    if len(t) > 1 and np.any(t[1:] < t[:-1]):
        arr = arr[np.argsort(t, kind="stable")]
    return arr


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build an evaluation scenario.")
    ap.add_argument("--name", required=True, help="scenario name, e.g. E0 or E2")
    ap.add_argument("--T", type=float, default=1.0, help="window seconds")
    ap.add_argument("--benign", required=True)
    ap.add_argument("--attack", help="attack events .bin (omit for background only)")
    ap.add_argument("--victim", default="auto",
                    help="'auto' = most-targeted destination (default), 'all' = keep every "
                         "SYN of the attack trace, or an IPv4 address")
    ap.add_argument("--t0-offset", type=float, default=DEFAULT_T0_OFFSET_S,
                    help="seconds from evaluation start to the attack start")
    ap.add_argument("--calibration-dir", default="data/calibration")
    ap.add_argument("--theta-f", type=int, help="override theta_f from the calibration JSON")
    ap.add_argument("--out", default="data/scenarios")
    args = ap.parse_args(argv)

    T_us = int(round(args.T * US))
    benign = _load_sorted(args.benign)
    bt = np.asarray(benign["t_us"])
    split = win.half_split_time(int(bt[0]), int(bt[-1]))
    i = win.split_halves(bt, split)
    bg_t, bg_src = bt[i:], np.asarray(benign["src"])[i:]
    eval_start, eval_end = split, int(bt[-1]) + 1  # half-open, last event included

    theta_f = args.theta_f
    if theta_f is None:
        theta_f = json.loads(cal.calibration_path(args.calibration_dir, args.T).read_text())["theta_f"]

    meta = {
        "name": args.name, "T_us": T_us, "T_s": args.T, "theta_f_for_heavy": theta_f,
        "benign_events": str(args.benign), "eval_interval_us": [eval_start, eval_end],
        "calibration_interval_us": [int(bt[0]), split],
        "n_background_events": int(len(bg_t)), "n_benign_calibration_events": int(i),
        "files": {"events": "events.bin", "windows": "windows.csv",
                  "heavy": "heavy.bin", "attack_sources": "attack_sources.bin"},
        "events_record": {"bytes": SCENARIO_DTYPE.itemsize, "endianness": "little",
                          "fields": [["t_us", "int64", 0], ["src", "uint32", 8],
                                     ["is_attack", "uint8", 12], ["pad", "uint8[3]", 13]]},
        "heavy_record": {"bytes": win.HEAVY_DTYPE.itemsize,
                         "fields": [["win", "uint32"], ["src", "uint32"], ["count", "uint32"]]},
    }
    kw = {}
    if args.attack:
        raw = ev.read_events(args.attack)
        sel, victim, _, total = select_attack_events(raw, args.victim)
        del raw
        att_new, n_active = compact_active_stretches(np.asarray(sel["t_us"]), T_EXT_US)
        t0 = eval_start + int(round(args.t0_offset * US))
        kw = dict(att_t_compact=att_new, att_src=np.asarray(sel["src"]), t0_us=t0)
        meta.update(
            attack_events=str(args.attack), t0_us=t0,
            victim_filter=args.victim,
            victim=None if victim is None else {
                "ip": ev.u32_to_ip(victim), "u32": victim,
                "syn_count": int(len(sel)), "total_syns": int(total),
                "share": len(sel) / total},
            attack_trace_total_syns=int(total),
            n_attack_events=int(len(sel)), n_attack_sources=int(len(np.unique(sel["src"]))),
            attack_active_windows_T_ext=n_active, T_ext_us=T_EXT_US,
            attack_compacted_span_us=int(att_new[-1]) if len(att_new) else 0,
        )
        del sel
        synthetic = attack_synthetic_block(args.attack)
        if synthetic is not None:
            meta["attack_synthetic"] = synthetic
    built = build_scenario(bg_t, bg_src, eval_start=eval_start, eval_end=eval_end,
                           T_us=T_us, theta_f=theta_f, **kw)
    meta.update(n_windows=built["n_windows"], n_attack_windows=built["n_attack_windows"],
                n_events=int(len(built["events"])), n_heavy_records=int(len(built["heavy"])))
    out_dir = Path(args.out) / f"{args.name}_T{args.T:g}"
    write_scenario(out_dir, built, meta)
    print(f"{out_dir}: {meta['n_windows']} windows, {meta['n_attack_windows']} attack, "
          f"{meta['n_events']} events"
          + (f", victim {meta['victim']['ip']} share {meta['victim']['share']:.4f}"
             if meta.get("victim") else ", all attack-trace SYNs kept" if "victim" in meta else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
