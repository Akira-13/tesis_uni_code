"""pcap -> SYN events, streamed through ``tcpdump``.

An *event* is one pure TCP SYN (SYN set, ACK clear) over IPv4. Events are
stored as fixed-size little-endian binary records (``EVENT_DTYPE``) with a
JSON sidecar describing the file.

Parser choice
-------------
The pcaps are ~2 GB each (25.6 M SYNs in the flood). We let ``tcpdump``
(libpcap, BPF in-kernel-style filtering) do the packet decoding and filtering
and parse its one-line-per-packet text output (``-nn -tt``) in Python, one
line at a time, flushing fixed-size numpy chunks to disk. Reasons: no
third-party dependency (dpkt is absent on the host); the BPF filter removes
~all non-SYN packets before Python sees them; memory stays O(chunk) no matter
how large the capture is. Hand-parsing the raw pcap stream with ``struct``
would be a little faster but needs link-type/VLAN/snaplen handling that
libpcap already gets right.

Record layout (``EVENT_DTYPE``, 16 bytes, little-endian, no padding)::

    int64  t_us   microseconds since the Unix epoch
    uint32 src    IPv4 source address as a host-order integer (a.b.c.d = a<<24|b<<16|c<<8|d)
    uint32 dst    IPv4 destination address, same encoding

CLI::

    python -m pds_tools.events --pcap data/raw/X.pcap --out data/interim/x_events.bin
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator

import numpy as np

EVENT_DTYPE = np.dtype([("t_us", "<i8"), ("src", "<u4"), ("dst", "<u4")])

# Pure SYN, IPv4 only. Evaluated by libpcap before any line reaches Python.
BPF_PURE_SYN = "ip and tcp[tcpflags] & (tcp-syn|tcp-ack) == tcp-syn"

DEFAULT_CHUNK = 1_000_000


def ip_to_u32(s: str) -> int:
    parts = s.split(".")
    if len(parts) != 4:
        raise ValueError(f"not an IPv4 address: {s!r}")
    a, b, c, d = (int(p) for p in parts)  # ValueError on non-numeric
    if not (0 <= a <= 255 and 0 <= b <= 255 and 0 <= c <= 255 and 0 <= d <= 255):
        raise ValueError(f"octet out of range: {s!r}")
    return (a << 24) | (b << 16) | (c << 8) | d


def u32_to_ip(n: int) -> str:
    n = int(n)
    return f"{n >> 24 & 255}.{n >> 16 & 255}.{n >> 8 & 255}.{n & 255}"


def _parse_ts_us(ts: str) -> int:
    sec, _, frac = ts.partition(".")
    frac = (frac + "000000")[:6]  # right-pad / truncate to microseconds
    return int(sec) * 1_000_000 + int(frac)


def parse_syn_line(line: str):
    """Parse one ``tcpdump -nn -tt`` line into ``(t_us, src, dst)``.

    Returns ``None`` for anything that is not an IPv4 TCP segment with SYN set
    and ACK clear (IPv6 ``IP6`` lines, SYN-ACKs, other protocols, truncated or
    malformed text).
    """
    parts = line.split(" ", 7)
    if len(parts) < 7 or parts[1] != "IP" or parts[3] != ">" or parts[5] != "Flags":
        return None
    flags = parts[6]
    if "S" not in flags or "." in flags:  # '.' is how tcpdump prints ACK
        return None
    try:
        src_ip, _, _ = parts[2].rpartition(".")
        dst_ip, _, _ = parts[4].rstrip(":").rpartition(".")
        return _parse_ts_us(parts[0]), ip_to_u32(src_ip), ip_to_u32(dst_ip)
    except ValueError:
        return None


@dataclass
class ParseStats:
    parsed: int = 0
    skipped: int = 0


def iter_event_chunks(
    lines: Iterable[str], chunk_size: int = DEFAULT_CHUNK, stats: ParseStats | None = None
) -> Iterator[np.ndarray]:
    """Group parsed events into arrays of at most ``chunk_size`` records."""
    stats = stats if stats is not None else ParseStats()
    buf: list[tuple[int, int, int]] = []
    for line in lines:
        rec = parse_syn_line(line.rstrip("\n"))
        if rec is None:
            stats.skipped += 1
            continue
        stats.parsed += 1
        buf.append(rec)
        if len(buf) >= chunk_size:
            yield np.array(buf, dtype=EVENT_DTYPE)
            buf = []
    if buf:
        yield np.array(buf, dtype=EVENT_DTYPE)


class EventSummary:
    """Incremental statistics over event chunks (O(distinct addresses) memory)."""

    def __init__(self) -> None:
        self.n = 0
        self.srcs: set[int] = set()
        self.dsts: Counter[int] = Counter()
        self.t_first: int | None = None
        self.t_last: int | None = None
        self.sorted = True

    def update(self, chunk: np.ndarray) -> None:
        if len(chunk) == 0:
            return
        t = chunk["t_us"]
        if self.t_last is not None and t[0] < self.t_last:
            self.sorted = False
        if len(t) > 1 and np.any(t[1:] < t[:-1]):
            self.sorted = False
        if self.t_first is None:
            self.t_first = int(t[0])
        self.t_first = min(self.t_first, int(t.min()))
        self.t_last = max(self.t_last if self.t_last is not None else int(t.max()), int(t.max()))
        self.n += len(chunk)
        self.srcs.update(np.unique(chunk["src"]).tolist())
        u, c = np.unique(chunk["dst"], return_counts=True)
        self.dsts.update(dict(zip(u.tolist(), c.tolist())))

    def to_dict(self) -> dict:
        d = {
            "n_events": self.n,
            "n_sources": len(self.srcs),
            "n_destinations": len(self.dsts),
            "t_first_us": self.t_first,
            "t_last_us": self.t_last,
            "span_s": None if self.t_first is None else (self.t_last - self.t_first) / 1e6,
            "sorted": self.sorted,
            "top_dst": None,
        }
        if self.dsts:
            ip, count = self.dsts.most_common(1)[0]
            d["top_dst"] = {"ip": u32_to_ip(ip), "u32": ip, "count": count,
                            "share": count / self.n}
        return d


def write_events(chunks: Iterable[np.ndarray], path, source: str = "", extra: dict | None = None) -> dict:
    """Stream chunks to ``path`` and write ``<path>.json``; return the metadata."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    summary = EventSummary()
    with open(path, "wb") as f:
        for chunk in chunks:
            chunk.astype(EVENT_DTYPE, copy=False).tofile(f)
            summary.update(chunk)
    meta = summary.to_dict()
    meta.update(
        source_pcap=source,
        bpf=BPF_PURE_SYN,
        record_dtype=[[n, EVENT_DTYPE[n].str] for n in EVENT_DTYPE.names],
        record_bytes=EVENT_DTYPE.itemsize,
        ip_encoding="host-order integer, a.b.c.d = a<<24|b<<16|c<<8|d",
    )
    meta.update(extra or {})
    Path(str(path) + ".json").write_text(json.dumps(meta, indent=2) + "\n")
    return meta


def read_events(path, mmap: bool = True) -> np.ndarray:
    """Load an events file (memory-mapped by default, so nothing is copied)."""
    if mmap and Path(path).stat().st_size > 0:
        return np.memmap(path, dtype=EVENT_DTYPE, mode="r")
    return np.fromfile(path, dtype=EVENT_DTYPE)


def tcpdump_lines(pcap, bpf: str = BPF_PURE_SYN, stderr_path=None) -> Iterator[str]:
    """Yield text lines from ``tcpdump -nn -tt -r pcap bpf`` without buffering."""
    errf = tempfile.TemporaryFile() if stderr_path is None else open(stderr_path, "wb")
    with errf:
        proc = subprocess.Popen(
            ["tcpdump", "-nn", "-tt", "-r", str(pcap), bpf],
            stdout=subprocess.PIPE, stderr=errf, text=True, errors="replace", bufsize=1 << 20,
        )
        try:
            for line in proc.stdout:
                yield line
        finally:
            proc.stdout.close()
            rc = proc.wait()
        if rc != 0:
            errf.seek(0)
            raise RuntimeError(f"tcpdump failed ({rc}): {errf.read().decode(errors='replace')}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Extract pure-SYN events from a pcap (streamed).")
    ap.add_argument("--pcap", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--chunk", type=int, default=DEFAULT_CHUNK)
    args = ap.parse_args(argv)

    stats = ParseStats()
    t0 = time.monotonic()
    meta = write_events(
        iter_event_chunks(tcpdump_lines(args.pcap), args.chunk, stats),
        args.out, source=str(args.pcap),
        extra={"lines_skipped": None},
    )
    meta["lines_skipped"] = stats.skipped
    Path(args.out + ".json").write_text(json.dumps(meta, indent=2) + "\n")
    print(f"{args.pcap}: {meta['n_events']} SYNs, {meta['n_sources']} sources, "
          f"span {meta['span_s']:.1f}s, sorted={meta['sorted']}, "
          f"top dst {meta['top_dst']}, {time.monotonic() - t0:.1f}s", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
