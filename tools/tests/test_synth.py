"""Tests for the deterministic synthetic pcap generator (pds_tools.synth)."""

import hashlib
import ipaddress
import json
import os
import random
import struct
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

import dpkt
import pytest

from pds_tools import synth

START = 1_700_000_000
START_US = START * 1_000_000

# Independent copy of the ranges the spoofed-source model must never emit.
EXCLUDED = [
    ipaddress.ip_network(n)
    for n in (
        "0.0.0.0/8",
        "10.0.0.0/8",
        "100.64.0.0/10",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "172.16.0.0/12",
        "192.0.0.0/24",
        "192.0.2.0/24",
        "192.168.0.0/16",
        "198.18.0.0/15",
        "198.51.100.0/24",
        "203.0.113.0/24",
        "224.0.0.0/3",  # 224.0.0.0/4 multicast and 240.0.0.0/4 reserved
    )
]


# --------------------------------------------------------------------------
# Helpers (independent of the implementation under test)
# --------------------------------------------------------------------------


def inet_checksum(data: bytes) -> int:
    """RFC 1071 one's complement sum over ``data``."""
    if len(data) % 2:
        data += b"\x00"
    total = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return total


def write_records(path: Path, records) -> Path:
    synth.write_pcap(str(path), records)
    return path


def read_pcap(path: Path):
    with open(path, "rb") as fh:
        reader = dpkt.pcap.Reader(fh)
        assert reader.datalink() == dpkt.pcap.DLT_EN10MB
        return [(ts, buf) for ts, buf in reader]


def parse(records):
    """Yield (ts_us, eth, ip) for every record, asserting Ethernet/IPv4."""
    for ts_us, frame in records:
        eth = dpkt.ethernet.Ethernet(frame)
        assert isinstance(eth.data, dpkt.ip.IP), "frame is not IPv4"
        yield ts_us, eth, eth.data


def pcap_endian(raw: bytes) -> str:
    """Struct byte-order prefix of a classic microsecond pcap file."""
    if struct.unpack_from("<I", raw)[0] == 0xA1B2C3D4:
        return "<"
    assert struct.unpack_from(">I", raw)[0] == 0xA1B2C3D4, "not a microsecond pcap"
    return ">"


def pcap_stamps(path: Path) -> list:
    """Exact integer microsecond timestamps from classic pcap record headers."""
    raw = path.read_bytes()
    endian = pcap_endian(raw)
    stamps, off = [], 24
    while off < len(raw):
        sec, usec, incl, _orig = struct.unpack_from(endian + "IIII", raw, off)
        stamps.append(sec * 1_000_000 + usec)
        off += 16 + incl
    return stamps


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ip_str(raw: bytes) -> str:
    return str(ipaddress.IPv4Address(raw))


def is_excluded(addr: str) -> bool:
    a = ipaddress.IPv4Address(addr)
    return any(a in net for net in EXCLUDED)


# --------------------------------------------------------------------------
# Fixtures: small, fast, seed-fixed runs
# --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def benign_records():
    return synth.generate_benign(
        random.Random(11),
        hosts=20,
        duration=300.0,
        session_interval=5.0,
        churn=30.0,
        start=START,
    )


@pytest.fixture(scope="module")
def spoof_records():
    return synth.generate_attack(
        random.Random(22),
        target="192.168.1.50",
        dport=80,
        pps=2000.0,
        duration=5.0,
        src_pool=0,
        start=START,
    )


@pytest.fixture(scope="module")
def pool_records():
    return synth.generate_attack(
        random.Random(33),
        target="192.168.1.50",
        dport=80,
        pps=500.0,
        duration=2.0,
        src_pool=10,
        start=START,
    )


# --------------------------------------------------------------------------
# 1. Determinism
# --------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["benign", "attack"])
def test_same_seed_is_byte_identical_and_different_seed_differs(tmp_path, kind):
    def build(seed, name):
        rng = random.Random(seed)
        if kind == "benign":
            recs = synth.generate_benign(
                rng, hosts=5, duration=20.0, session_interval=5.0, churn=10.0, start=START
            )
        else:
            recs = synth.generate_attack(
                rng, target="192.168.1.50", dport=80, pps=300.0, duration=1.0,
                src_pool=0, start=START,
            )
        return sha256_file(write_records(tmp_path / name, recs))

    a = build(1234, "a.pcap")
    b = build(1234, "b.pcap")
    c = build(4321, "c.pcap")
    assert a == b
    assert a != c


# --------------------------------------------------------------------------
# 2. Readability, ordering, framing
# --------------------------------------------------------------------------


@pytest.mark.parametrize("fixture", ["benign_records", "spoof_records"])
def test_pcap_readable_ordered_and_ethernet_ipv4(tmp_path, request, fixture):
    records = request.getfixturevalue(fixture)
    path = write_records(tmp_path / "out.pcap", records)

    raw = path.read_bytes()
    endian = pcap_endian(raw)  # classic libpcap, microsecond resolution
    _magic, _vmaj, _vmin, _tz, _sig, _snap, linktype = struct.unpack(
        endian + "IHHiIII", raw[:24]
    )
    assert linktype == 1  # DLT_EN10MB

    read_back = read_pcap(path)
    assert len(read_back) == len(records) > 0

    stamps = [ts for ts, _ in records]
    assert stamps == sorted(stamps)
    assert all(isinstance(ts, int) for ts in stamps)

    # Timestamps survive the file round trip at microsecond precision.
    assert pcap_stamps(path) == stamps

    for (_, frame), (_, buf) in zip(records, read_back):
        assert frame == buf
    for _ in parse(records):
        pass


# --------------------------------------------------------------------------
# 3. Checksums
# --------------------------------------------------------------------------


@pytest.mark.parametrize("fixture", ["benign_records", "spoof_records"])
def test_ip_and_transport_checksums_valid(request, fixture):
    records = request.getfixturevalue(fixture)
    seen_udp = False
    for _, frame in records:
        ip_bytes = frame[14:]
        ihl = (ip_bytes[0] & 0x0F) * 4
        assert ip_bytes[0] >> 4 == 4
        total_len = struct.unpack("!H", ip_bytes[2:4])[0]
        assert total_len == len(ip_bytes)
        assert inet_checksum(ip_bytes[:ihl]) == 0xFFFF, "bad IPv4 header checksum"

        proto = ip_bytes[9]
        assert proto in (dpkt.ip.IP_PROTO_TCP, dpkt.ip.IP_PROTO_UDP)
        segment = ip_bytes[ihl:total_len]
        pseudo = ip_bytes[12:20] + struct.pack("!BBH", 0, proto, len(segment))
        assert inet_checksum(pseudo + segment) == 0xFFFF, "bad transport checksum"
        if proto == dpkt.ip.IP_PROTO_UDP:
            seen_udp = True
            assert struct.unpack("!H", segment[6:8])[0] != 0  # checksum present
    if fixture == "benign_records":
        assert seen_udp, "benign traffic should include DNS over UDP"


# --------------------------------------------------------------------------
# 4. Benign model
# --------------------------------------------------------------------------


def test_benign_handshakes_and_sequence_numbers(benign_records):
    flows = defaultdict(list)  # client 4-tuple -> [(ts, direction, tcp)]
    syns = {}
    for ts, _eth, ip in parse(benign_records):
        if not isinstance(ip.data, dpkt.tcp.TCP):
            continue
        tcp = ip.data
        fwd = (ip.src, tcp.sport, ip.dst, tcp.dport)
        rev = (ip.dst, tcp.dport, ip.src, tcp.sport)
        if tcp.flags & dpkt.tcp.TH_SYN and not tcp.flags & dpkt.tcp.TH_ACK:
            assert fwd not in syns, "4-tuple reused"
            syns[fwd] = tcp.seq
            flows[fwd].append((ts, "c", tcp))
        elif fwd in syns:
            flows[fwd].append((ts, "c", tcp))
        elif rev in syns:
            flows[rev].append((ts, "s", tcp))
        else:
            pytest.fail("TCP packet outside any client-initiated session")

    assert len(syns) > 100
    mask = 0xFFFFFFFF
    for key, pkts in flows.items():
        (t0, d0, syn), (t1, d1, synack), (t2, d2, ack) = pkts[:3]
        assert (d0, d1, d2) == ("c", "s", "c")
        assert t0 <= t1 <= t2
        assert synack.flags & (dpkt.tcp.TH_SYN | dpkt.tcp.TH_ACK) == (
            dpkt.tcp.TH_SYN | dpkt.tcp.TH_ACK
        )
        assert synack.ack == (syn.seq + 1) & mask
        assert ack.flags & dpkt.tcp.TH_ACK and not ack.flags & dpkt.tcp.TH_SYN
        assert ack.seq == (syn.seq + 1) & mask
        assert ack.ack == (synack.seq + 1) & mask

        # Full stream consistency: each side's seq advances by payload length
        # (+1 for SYN/FIN) and every ACK acknowledges everything sent so far.
        nxt = {"c": syn.seq, "s": synack.seq}
        fins = set()
        for _ts, d, tcp in pkts:
            other = "s" if d == "c" else "c"
            assert tcp.seq == nxt[d] & mask, f"seq gap in flow {key}"
            if tcp.flags & dpkt.tcp.TH_ACK:
                assert tcp.ack == nxt[other] & mask, f"ack mismatch in flow {key}"
            adv = len(tcp.data)
            if tcp.flags & dpkt.tcp.TH_SYN:
                adv += 1
            if tcp.flags & dpkt.tcp.TH_FIN:
                adv += 1
                fins.add(d)
            nxt[d] = nxt[d] + adv
        assert fins == {"c", "s"}, "session not torn down with FIN from both sides"
        assert any(len(t.data) for _, d, t in pkts if d == "c")
        assert any(len(t.data) for _, d, t in pkts if d == "s")


def test_benign_clients_hosts_plus_churn_and_duration(benign_records):
    hosts = 20
    duration = 300.0
    client_first_seen = {}
    dns_queries = 0
    for ts, _eth, ip in parse(benign_records):
        assert START_US <= ts < START_US + int(duration * 1_000_000)
        tcp = ip.data
        if isinstance(tcp, dpkt.tcp.TCP) and tcp.flags & dpkt.tcp.TH_SYN and not (
            tcp.flags & dpkt.tcp.TH_ACK
        ):
            client_first_seen.setdefault(ip_str(ip.src), ts)
            assert tcp.dport in (1883, 443)
        if isinstance(ip.data, dpkt.udp.UDP) and ip.data.dport == 53:
            dns_queries += 1
            assert ip_str(ip.dst) == "192.168.1.1"

    base = {f"192.168.1.{10 + i}" for i in range(hosts)}
    churned = set(client_first_seen) - base
    assert base <= set(client_first_seen), "every configured host should be active"

    # Churned devices come from 192.168.1.200 upward, contiguously.
    churn_octets = sorted(int(a.rsplit(".", 1)[1]) for a in churned)
    assert churn_octets == list(range(200, 200 + len(churn_octets)))
    # Poisson with mean duration/churn = 10 joins.
    assert 3 <= len(churned) <= 20
    # They join during the capture, not at its start.
    assert all(client_first_seen[a] > START_US + 1_000_000 for a in churned)
    assert len(client_first_seen) == hosts + len(churned)
    assert dns_queries > 0


def test_benign_servers_and_macs_are_stable(benign_records):
    mac_of = {}
    servers = set()
    for _ts, eth, ip in parse(benign_records):
        src = ip_str(ip.src)
        if src.startswith("192.168.1."):
            mac_of.setdefault(src, eth.src)
            assert mac_of[src] == eth.src, f"MAC for {src} changed"
        tcp = ip.data
        if isinstance(tcp, dpkt.tcp.TCP) and tcp.flags & dpkt.tcp.TH_SYN and not (
            tcp.flags & dpkt.tcp.TH_ACK
        ):
            servers.add((ip_str(ip.dst), tcp.dport))
        assert 1 <= ip.ttl <= 255
    assert ("192.168.1.2", 1883) in servers
    assert any(
        ipaddress.IPv4Address(d) in ipaddress.ip_network("203.0.113.0/24") and p == 443
        for d, p in servers
    )


# --------------------------------------------------------------------------
# 5. Attack, spoofed sources
# --------------------------------------------------------------------------


def test_attack_spoofed_properties(spoof_records):
    pps, duration = 2000.0, 5.0
    sources = set()
    ttls = set()
    count = 0
    for ts, _eth, ip in parse(spoof_records):
        count += 1
        assert START_US <= ts < START_US + int(duration * 1_000_000)
        tcp = ip.data
        assert isinstance(tcp, dpkt.tcp.TCP)
        assert tcp.flags & dpkt.tcp.TH_SYN
        assert not tcp.flags & dpkt.tcp.TH_ACK
        assert not tcp.flags & (dpkt.tcp.TH_RST | dpkt.tcp.TH_FIN)
        assert ip_str(ip.dst) == "192.168.1.50"
        assert tcp.dport == 80
        src = ip_str(ip.src)
        assert not is_excluded(src), f"excluded source {src}"
        sources.add(src)
        ttls.add(ip.ttl)

    assert len(sources) >= 0.99 * count
    assert len(ttls) > 5
    rate = count / duration
    assert abs(rate - pps) <= 0.05 * pps


def test_attack_is_reproducible_and_seed_sensitive():
    kwargs = dict(target="192.168.1.50", dport=80, pps=200.0, duration=1.0, src_pool=0,
                  start=START)
    a = synth.generate_attack(random.Random(5), **kwargs)
    b = synth.generate_attack(random.Random(5), **kwargs)
    c = synth.generate_attack(random.Random(6), **kwargs)
    assert a == b
    assert a != c


# --------------------------------------------------------------------------
# 6. Attack, fixed bot pool (unspoofed)
# --------------------------------------------------------------------------


def test_attack_src_pool_uses_exactly_n_sources(pool_records):
    sources = {ip_str(ip.src) for _ts, _eth, ip in parse(pool_records)}
    assert len(sources) == 10
    assert not any(is_excluded(s) for s in sources)


def test_attack_custom_target_and_port():
    recs = synth.generate_attack(
        random.Random(1), target="10.1.2.3", dport=8080, pps=100.0, duration=1.0,
        src_pool=3, start=START,
    )
    for _ts, _eth, ip in parse(recs):
        assert ip_str(ip.dst) == "10.1.2.3"
        assert ip.data.dport == 8080


# --------------------------------------------------------------------------
# 7. CLI end to end
# --------------------------------------------------------------------------


def _check_meta(out: Path, subcommand: str, seed: int, expected_params: dict):
    assert out.is_file()
    meta_path = Path(str(out) + ".meta.json")
    assert meta_path.is_file()
    meta = json.loads(meta_path.read_text())

    records = read_pcap(out)
    stamps = pcap_stamps(out)
    sources = {ip_str(dpkt.ethernet.Ethernet(buf).data.src) for _, buf in records}

    assert meta["generator"] == "pds_tools.synth"
    assert meta["version"] == synth.__version__
    assert meta["subcommand"] == subcommand
    assert meta["seed"] == seed
    for key, value in expected_params.items():
        assert meta["parameters"][key] == value, key
    assert meta["packet_count"] == len(records)
    assert meta["distinct_src_ips"] == len(sources)
    assert meta["first_ts_us"] == stamps[0]
    assert meta["last_ts_us"] == stamps[-1]
    assert meta["pcap_sha256"] == sha256_file(out)
    return meta


def test_cli_attack_end_to_end(tmp_path):
    out = tmp_path / "attack.pcap"
    rc = synth.main([
        "attack", "--out", str(out), "--seed", "7", "--pps", "300",
        "--duration", "1", "--src-pool", "10",
    ])
    assert rc == 0
    meta = _check_meta(
        out, "attack", 7,
        {"pps": 300.0, "duration": 1.0, "src_pool": 10, "target": "192.168.1.50",
         "dport": 80, "start": START},
    )
    assert meta["distinct_src_ips"] == 10


def test_cli_benign_end_to_end_via_module(tmp_path):
    out = tmp_path / "benign.pcap"
    env = dict(os.environ)
    src_dir = str(Path(synth.__file__).resolve().parents[1])
    env["PYTHONPATH"] = src_dir + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.run(
        [sys.executable, "-m", "pds_tools.synth", "benign", "--out", str(out),
         "--seed", "3", "--hosts", "5", "--duration", "20", "--start", "1600000000"],
        env=env, capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    meta = _check_meta(
        out, "benign", 3,
        {"hosts": 5, "duration": 20.0, "session_interval": 5.0, "churn": 30.0,
         "start": 1600000000},
    )
    assert meta["first_ts_us"] >= 1_600_000_000 * 1_000_000


@pytest.mark.parametrize(
    "argv",
    [
        ["attack", "--seed", "1", "--pps", "0"],
        ["attack", "--seed", "1", "--src-pool", "-1"],
        ["benign", "--seed", "1", "--hosts", "0"],
        ["benign", "--seed", "1", "--duration", "-5"],
    ],
)
def test_cli_rejects_invalid_parameters(tmp_path, argv):
    with pytest.raises(SystemExit) as exc:
        synth.main(argv + ["--out", str(tmp_path / "x.pcap")])
    assert exc.value.code != 0
    assert not (tmp_path / "x.pcap").exists()
