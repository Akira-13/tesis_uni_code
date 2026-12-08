"""Tests for pcap -> events extraction (tcpdump text parser, chunking, I/O)."""

import json

import numpy as np
import pytest

from pds_tools import events as ev

SYN = (
    "1665162901.611946 IP 192.168.137.41.51746 > 157.249.81.141.80: "
    "Flags [S], seq 2868525273, win 14600, options [mss 1460], length 0"
)


def test_ip_roundtrip():
    assert ev.ip_to_u32("192.168.1.1") == 0xC0A80101
    assert ev.u32_to_ip(0xC0A80101) == "192.168.1.1"
    assert ev.ip_to_u32("0.0.0.0") == 0
    assert ev.ip_to_u32("255.255.255.255") == 0xFFFFFFFF


@pytest.mark.parametrize("bad", ["1.2.3", "1.2.3.256", "a.b.c.d", "1.2.3.4.5", ""])
def test_ip_to_u32_rejects_malformed(bad):
    with pytest.raises(ValueError):
        ev.ip_to_u32(bad)


def test_parse_pure_syn():
    t_us, src, dst = ev.parse_syn_line(SYN)
    assert t_us == 1665162901611946
    assert ev.u32_to_ip(src) == "192.168.137.41"
    assert ev.u32_to_ip(dst) == "157.249.81.141"


def test_parse_syn_with_ecn_flags_is_pure_syn():
    line = SYN.replace("Flags [S]", "Flags [SEW]")
    assert ev.parse_syn_line(line) is not None


def test_parse_timestamp_precision_variants():
    # Nanosecond-precision capture printed by tcpdump: truncate to microseconds.
    line = SYN.replace("1665162901.611946", "1665162901.611946789")
    assert ev.parse_syn_line(line)[0] == 1665162901611946
    # Short fraction is right-padded, never misread as microseconds.
    line = SYN.replace("1665162901.611946", "1665162901.5")
    assert ev.parse_syn_line(line)[0] == 1665162901500000


@pytest.mark.parametrize(
    "line",
    [
        "",
        "garbage",
        SYN.replace("Flags [S]", "Flags [S.]"),  # SYN-ACK
        SYN.replace("Flags [S]", "Flags [.]"),  # plain ACK
        SYN.replace("Flags [S]", "Flags [P.]"),
        SYN.replace("Flags [S]", "Flags [R]"),
        SYN.replace(" IP ", " IP6 "),  # IPv6 header token
        "1665162901.611946 IP6 fe80::1.123 > ff02::1.123: Flags [S], seq 1",
        SYN.replace("192.168.137.41.51746", "192.168.137.41"),  # no port
        SYN.replace("157.249.81.141.80:", "157.249.81.999.80:"),
        SYN.replace("1665162901.611946", "notatime"),
        "1665162901.611946 ARP, Request who-has 1.2.3.4 tell 1.2.3.5, length 28",
        "1665162901.611946 IP 1.2.3.4 > 5.6.7.8: ICMP echo request, id 1",
    ],
)
def test_parse_rejects_non_syn_malformed_and_ipv6(line):
    assert ev.parse_syn_line(line) is None


def test_iter_event_chunks_chunking_and_stats():
    lines = [SYN, "junk", SYN.replace("611946", "611947"), SYN.replace("611946", "611948")]
    stats = ev.ParseStats()
    chunks = list(ev.iter_event_chunks(iter(lines), chunk_size=2, stats=stats))
    assert [len(c) for c in chunks] == [2, 1]
    assert chunks[0].dtype == ev.EVENT_DTYPE
    assert chunks[0]["t_us"].tolist() == [1665162901611946, 1665162901611947]
    assert stats.parsed == 3 and stats.skipped == 1


def test_iter_event_chunks_empty():
    assert list(ev.iter_event_chunks(iter([]), chunk_size=4)) == []


def test_summary_accumulates_across_chunks():
    def mk(rows):
        return np.array(rows, dtype=ev.EVENT_DTYPE)

    s = ev.EventSummary()
    s.update(mk([(10, 1, 100), (20, 2, 100)]))
    s.update(mk([(30, 1, 200), (40, 3, 100)]))
    d = s.to_dict()
    assert d["n_events"] == 4
    assert d["n_sources"] == 3
    assert d["t_first_us"] == 10 and d["t_last_us"] == 40
    assert d["sorted"] is True
    assert d["top_dst"]["ip"] == ev.u32_to_ip(100)
    assert d["top_dst"]["count"] == 3
    assert d["top_dst"]["share"] == pytest.approx(0.75)


def test_summary_detects_unsorted_across_chunk_boundary():
    s = ev.EventSummary()
    s.update(np.array([(10, 1, 1), (20, 1, 1)], dtype=ev.EVENT_DTYPE))
    s.update(np.array([(15, 1, 1)], dtype=ev.EVENT_DTYPE))
    assert s.to_dict()["sorted"] is False


def test_write_and_read_events(tmp_path):
    lines = [SYN, SYN.replace("611946", "700000")]
    out = tmp_path / "e.bin"
    meta = ev.write_events(ev.iter_event_chunks(iter(lines), 1), out, source="x.pcap")
    assert out.stat().st_size == 2 * ev.EVENT_DTYPE.itemsize == 32
    assert meta["n_events"] == 2 and meta["source_pcap"] == "x.pcap"
    side = json.loads((tmp_path / "e.bin.json").read_text())
    assert side["n_events"] == 2
    arr = ev.read_events(out)
    assert arr["t_us"].tolist() == [1665162901611946, 1665162901700000]
    # little-endian packed layout is part of the contract
    assert out.read_bytes()[:8] == (1665162901611946).to_bytes(8, "little")


def test_event_dtype_layout():
    assert ev.EVENT_DTYPE.itemsize == 16
    assert ev.EVENT_DTYPE.names == ("t_us", "src", "dst")
