"""Synthetic random-source SYN flood, written directly as an events file.

Provisional stand-in for a future ``hping3 --rand-source`` lab capture: no pcap
is involved. The output is an ``events.EVENT_DTYPE`` file plus the usual JSON
sidecar, so it feeds ``scenario`` through ``--attack`` like any extracted trace
(the sidecar carries a ``synthetic`` block that ``scenario`` copies to
``meta.json``, which is where the seed is recorded).

Model
-----
* **Arrivals: homogeneous Poisson process** of intensity ``rate`` SYN/s over
  ``[start, start + duration)``. A constant rate with jitter would make every
  one-second window hold almost exactly ``rate`` packets; hping3 in flood mode
  is limited by the host, not by a clock, so its per-window count fluctuates.
  The process is generated per one-second slice: ``n ~ Poisson(rate * len)``
  and ``n`` integer microsecond timestamps drawn uniformly in the slice (the
  conditional distribution of a Poisson process given ``n``), then sorted.
  Timestamps are therefore integer microseconds and ties are possible (and
  allowed) at very high rates.
* **Sources: a fresh uniformly random public IPv4 address per packet** (spoofed
  source, as ``hping3 --rand-source``). Sampling is exact (no rejection): an
  index is drawn in ``[0, n_allowed)`` and mapped through the cumulative sizes
  of the allowed intervals. Repeats are allowed and happen naturally by chance.
  Excluded blocks: 0/8, 10/8, 127/8, 169.254/16, 172.16/12, 192.168/16 and
  224/4 together with everything above (multicast and reserved).
* **Destination**: constant ``victim``.
* **Determinism**: one ``numpy.random.default_rng(seed)`` stream consumed in a
  fixed order per slice (count, times, sources), so output depends only on the
  parameters. Memory is O(one slice).

CLI::

    python -m pds_tools.synth_events --rate 20000 --duration 600 --seed 40 \
        --victim 192.168.137.99 --out data/interim/synth/E4_events.bin
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Iterator

import numpy as np

from .events import EVENT_DTYPE, ip_to_u32, read_events, u32_to_ip

US = 1_000_000
SLICE_US = US  # Poisson slice; independent of the downstream window length

_TOP = 1 << 32
# Half-open [lo, hi) blocks that never appear as a source, sorted by lo.
EXCLUDED_RANGES: tuple[tuple[int, int], ...] = (
    (ip_to_u32("0.0.0.0"), ip_to_u32("1.0.0.0")),
    (ip_to_u32("10.0.0.0"), ip_to_u32("11.0.0.0")),
    (ip_to_u32("127.0.0.0"), ip_to_u32("128.0.0.0")),
    (ip_to_u32("169.254.0.0"), ip_to_u32("169.255.0.0")),
    (ip_to_u32("172.16.0.0"), ip_to_u32("172.32.0.0")),
    (ip_to_u32("192.168.0.0"), ip_to_u32("192.169.0.0")),
    (ip_to_u32("224.0.0.0"), _TOP),
)
EXCLUDED_CIDR = ("0.0.0.0/8", "10.0.0.0/8", "127.0.0.0/8", "169.254.0.0/16",
                 "172.16.0.0/12", "192.168.0.0/16", "224.0.0.0/4 and above")


def allowed_intervals() -> list[tuple[int, int]]:
    """Complement of ``EXCLUDED_RANGES`` in the 32-bit space, as half-open intervals."""
    out, cur = [], 0
    for lo, hi in EXCLUDED_RANGES:
        if lo > cur:
            out.append((cur, lo))
        cur = max(cur, hi)
    if cur < _TOP:
        out.append((cur, _TOP))
    return out


_ALLOWED = allowed_intervals()
_ALLOWED_LO = np.array([lo for lo, _ in _ALLOWED], dtype=np.int64)
_ALLOWED_CUM = np.concatenate(([0], np.cumsum([hi - lo for lo, hi in _ALLOWED]))).astype(np.int64)
N_ALLOWED = int(_ALLOWED_CUM[-1])


def random_public_sources(rng: np.random.Generator, n: int) -> np.ndarray:
    """``n`` i.i.d. uniform addresses over the allowed (public) IPv4 space."""
    idx = rng.integers(0, N_ALLOWED, size=n, dtype=np.int64)
    k = np.searchsorted(_ALLOWED_CUM, idx, side="right") - 1
    return (_ALLOWED_LO[k] + (idx - _ALLOWED_CUM[k])).astype(np.uint32)


def iter_syn_flood(rate: float, duration_s: float, seed: int, victim: str,
                   start_us: int = 0) -> Iterator[np.ndarray]:
    """Yield time-sorted ``EVENT_DTYPE`` chunks, one per one-second slice."""
    if not rate > 0:
        raise ValueError("rate must be positive")
    if not duration_s > 0:
        raise ValueError("duration must be positive")
    dst = ip_to_u32(victim)
    total_us = int(round(duration_s * US))
    rng = np.random.default_rng(seed)
    for off in range(0, total_us, SLICE_US):
        length = min(SLICE_US, total_us - off)
        n = int(rng.poisson(rate * length / US))
        chunk = np.empty(n, dtype=EVENT_DTYPE)
        t = rng.integers(0, length, size=n, dtype=np.int64)
        t.sort()
        chunk["t_us"] = start_us + off + t
        chunk["src"] = random_public_sources(rng, n)
        chunk["dst"] = dst
        yield chunk


def generate(path, *, rate: float, duration: float, seed: int, victim: str,
             start_us: int = 0) -> dict:
    """Stream the flood to ``path`` and write ``<path>.json``; return the metadata."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    t_first = t_last = None
    with open(path, "wb") as f:
        for chunk in iter_syn_flood(rate, duration, seed, victim, start_us):
            if len(chunk):
                chunk.tofile(f)
                n += len(chunk)
                t_first = int(chunk["t_us"][0]) if t_first is None else t_first
                t_last = int(chunk["t_us"][-1])
    n_sources = len(np.unique(np.asarray(read_events(path)["src"]))) if n else 0
    v = ip_to_u32(victim)
    meta = {
        "n_events": n,
        "n_sources": n_sources,
        "n_destinations": 1 if n else 0,
        "t_first_us": t_first,
        "t_last_us": t_last,
        "span_s": None if t_first is None else (t_last - t_first) / US,
        "sorted": True,
        "top_dst": {"ip": victim, "u32": v, "count": n, "share": 1.0} if n else None,
        "source_pcap": "",
        "record_dtype": [[nm, EVENT_DTYPE[nm].str] for nm in EVENT_DTYPE.names],
        "record_bytes": EVENT_DTYPE.itemsize,
        "ip_encoding": "host-order integer, a.b.c.d = a<<24|b<<16|c<<8|d",
        "synthetic": {
            "kind": "random_source_syn_flood",
            "provisional_for": "hping3 --rand-source lab capture",
            "seed": int(seed),
            "rate_syn_per_s": rate,
            "duration_s": duration,
            "start_us": int(start_us),
            "victim": u32_to_ip(v),
            "arrival": "poisson",
            "slice_us": SLICE_US,
            "sources": "fresh uniform public IPv4 per packet",
            "excluded_source_ranges": list(EXCLUDED_CIDR),
            "rng": "numpy.random.default_rng (PCG64)",
        },
    }
    Path(str(path) + ".json").write_text(json.dumps(meta, indent=2) + "\n")
    return meta


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Generate a synthetic random-source SYN flood.")
    ap.add_argument("--rate", type=float, required=True, help="mean SYN/s")
    ap.add_argument("--duration", type=float, required=True, help="seconds")
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--victim", default="192.168.137.99", help="constant destination IPv4")
    ap.add_argument("--start-us", type=int, default=0, help="first possible timestamp (us)")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    m = generate(args.out, rate=args.rate, duration=args.duration, seed=args.seed,
                 victim=args.victim, start_us=args.start_us)
    print(f"{args.out}: {m['n_events']} SYNs, {m['n_sources']} distinct sources, "
          f"span {m['span_s']:.1f}s", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
