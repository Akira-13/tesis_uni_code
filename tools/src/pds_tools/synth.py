"""Deterministic synthetic pcap generator for benign IoT traffic and SYN floods.

The generator produces the same shape as the real captures used later in the
thesis (CICIoT2023): one benign capture and one attack capture, as separate
classic libpcap files (DLT_EN10MB, microsecond timestamps). Downstream tools
(pcap2events, scenario merging, labelling) therefore never need to know
whether their input is synthetic or real.

Design
------
Generation is pure: ``generate_benign`` and ``generate_attack`` take explicit
parameters and a ``random.Random`` instance and return a list of
``(ts_us, frame)`` records sorted by timestamp. They never touch the global
``random`` module or the wall clock, so the same seed and parameters always
produce byte-identical output. ``write_pcap`` is the only I/O step.

Every frame is Ethernet + IPv4 + TCP or UDP with valid IPv4 and transport
checksums (computed by dpkt when the packet is serialised).

Benign model (``benign``)
-------------------------
* ``hosts`` IoT devices at 192.168.1.10 onward. Each device has a stable,
  locally administered MAC derived from its IPv4 address, a stable initial
  TTL, TCP window size and IP ID counter.
* Servers: an MQTT broker at 192.168.1.2:1883 (TCP), cloud endpoints in
  203.0.113.0/24 (TEST-NET-3) on port 443 (TCP), and the DNS resolver at
  192.168.1.1:53 (UDP), which is also the default gateway.
* Each device starts sessions as a Poisson process with mean inter-arrival
  ``session_interval`` seconds. A TCP session is a complete exchange:
  SYN, SYN-ACK, ACK, request/response data segments in both directions and a
  FIN/ACK teardown, with consistent sequence/acknowledgement numbers and
  small, realistic delays (LAN or WAN round-trip times). MQTT sessions carry
  well-formed MQTT 3.1.1 control packets (CONNECT/CONNACK, PUBLISH QoS 1 /
  PUBACK, DISCONNECT); cloud sessions carry TLS application-data records with
  opaque random bodies (the TLS handshake is not modelled). Cloud sessions
  are often preceded by a DNS A query/response.
* Churn: new devices join during the capture as a Poisson process with mean
  inter-arrival ``churn`` seconds (0 disables churn), taking addresses from
  192.168.1.200 onward (at most 55 devices, up to 192.168.1.254). A joining
  device starts a session immediately and then behaves like any other host.
  Churn keeps benign source novelty above zero, so the detector baseline is
  not trivially easy.
* Sessions that would not finish before ``duration`` are omitted, so every
  emitted handshake is complete and every packet lies inside the capture.
* ARP, DHCP, IPv6 and link-layer control traffic are not modelled.

Attack model (``attack``)
-------------------------
A SYN flood toward ``target``:``dport`` with exponential inter-arrivals
around ``pps`` packets per second for ``duration`` seconds. Every packet is a
bare TCP SYN (no ACK, no options) with a random source port, random ISN,
random IP ID and varied TTL. No replies are generated.

Source selection:

* ``src_pool = 0`` (spoofed): every packet uses a fresh, uniformly random
  public IPv4 address. Reserved, private, documentation, shared, loopback,
  link-local, benchmarking, multicast and future-use ranges are excluded (see
  ``EXCLUDED_NETWORKS``). TTLs are drawn per packet.
* ``src_pool = N > 0`` (unspoofed botnet): N distinct public addresses are
  chosen once and each packet picks one of them uniformly. Each bot keeps a
  stable TTL. ``N = 10`` is the "no-spoof" scenario.

The detector counts, per time window, source addresses never seen before
(Bloom Filter novelty). Sweeping ``src_pool`` from small N to 0 (one fresh
source per packet) is how the thesis measures the Bloom Filter's sensitivity
to the number of distinct sources in a flood.

CLI
---
``python -m pds_tools.synth {benign,attack} --out PATH --seed INT [options]``
writes ``PATH`` and a sidecar ``PATH.meta.json`` with the generator name and
version, subcommand, parameters, seed, packet count, distinct source IP
count, first/last timestamps (microseconds) and the SHA256 of the pcap.
"""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import random
import sys
from dataclasses import dataclass
from fractions import Fraction

import dpkt

from pds_tools import __version__

GENERATOR = "pds_tools.synth"
DEFAULT_START = 1_700_000_000
US_PER_S = 1_000_000

Record = tuple[int, bytes]

# --------------------------------------------------------------------------
# Addressing
# --------------------------------------------------------------------------

LAN_PREFIX = "192.168.1."
GATEWAY_IP = "192.168.1.1"  # default gateway and DNS resolver
BROKER_IP = "192.168.1.2"
FIRST_HOST_OCTET = 10
MAX_HOSTS = 190  # 192.168.1.10 .. 192.168.1.199
FIRST_CHURN_OCTET = 200
MAX_CHURN = 55  # 192.168.1.200 .. 192.168.1.254

MQTT_PORT = 1883
HTTPS_PORT = 443
DNS_PORT = 53

# (address, DNS name, initial TTL as seen at the capture point, base RTT s)
CLOUD_ENDPOINTS = (
    ("203.0.113.10", "api.iot.example.com", 52, 0.028),
    ("203.0.113.20", "telemetry.iot.example.com", 49, 0.045),
    ("203.0.113.30", "ota.vendor.example.net", 113, 0.072),
)

EXCLUDED_NETWORKS = tuple(
    ipaddress.ip_network(n)
    for n in (
        "0.0.0.0/8",  # "this" network
        "10.0.0.0/8",  # private
        "100.64.0.0/10",  # shared address space (CGNAT)
        "127.0.0.0/8",  # loopback
        "169.254.0.0/16",  # link-local
        "172.16.0.0/12",  # private
        "192.0.0.0/24",  # IETF protocol assignments
        "192.0.2.0/24",  # TEST-NET-1
        "192.168.0.0/16",  # private
        "198.18.0.0/15",  # benchmarking
        "198.51.100.0/24",  # TEST-NET-2
        "203.0.113.0/24",  # TEST-NET-3
        "224.0.0.0/3",  # multicast (224/4), reserved (240/4), broadcast
    )
)
_EXCLUDED_MASKS = tuple(
    (int(n.network_address), int(n.netmask)) for n in EXCLUDED_NETWORKS
)

_MSS_OPTION = b"\x02\x04\x05\xb4"  # MSS 1460
_TCP_SYN = dpkt.tcp.TH_SYN
_TCP_ACK = dpkt.tcp.TH_ACK
_TCP_PSH_ACK = dpkt.tcp.TH_PUSH | dpkt.tcp.TH_ACK
_TCP_FIN_ACK = dpkt.tcp.TH_FIN | dpkt.tcp.TH_ACK
_SEQ_MASK = 0xFFFFFFFF


def _ip_bytes(addr: str) -> bytes:
    return ipaddress.IPv4Address(addr).packed


def mac_for(addr: str) -> bytes:
    """Stable, locally administered MAC for an IPv4 address (02:00:a.b.c.d)."""
    return b"\x02\x00" + _ip_bytes(addr)


def _is_excluded(value: int) -> bool:
    return any(value & mask == net for net, mask in _EXCLUDED_MASKS)


def random_public_ipv4(rng: random.Random) -> bytes:
    """Uniformly random IPv4 address outside ``EXCLUDED_NETWORKS``."""
    while True:
        value = rng.getrandbits(32)
        if not _is_excluded(value):
            return value.to_bytes(4, "big")


def _us(seconds: float) -> int:
    """Seconds to integer microseconds, never less than 1 for a delay."""
    return max(1, int(round(seconds * US_PER_S)))


# --------------------------------------------------------------------------
# Frame building
# --------------------------------------------------------------------------


@dataclass
class _Node:
    """An IPv4 endpoint as seen on the capture segment."""

    ip: bytes
    mac: bytes  # on-LAN MAC: the gateway's MAC for remote nodes
    ttl: int
    win: int
    ip_id: int

    def next_id(self) -> int:
        self.ip_id = (self.ip_id + 1) & 0xFFFF
        return self.ip_id


def _frame(src: _Node, dst: _Node, ttl: int, ip_id: int, proto: int, l4) -> bytes:
    ip = dpkt.ip.IP(src=src.ip, dst=dst.ip, p=proto, ttl=ttl, id=ip_id, data=l4)
    if proto == dpkt.ip.IP_PROTO_TCP:
        ip.df = 1
    eth = dpkt.ethernet.Ethernet(
        src=src.mac, dst=dst.mac, type=dpkt.ethernet.ETH_TYPE_IP, data=ip
    )
    return bytes(eth)  # dpkt fills in lengths and IPv4/TCP/UDP checksums


def tcp_frame(
    src: _Node,
    dst: _Node,
    *,
    sport: int,
    dport: int,
    seq: int,
    ack: int,
    flags: int,
    win: int,
    ttl: int | None = None,
    ip_id: int | None = None,
    payload: bytes = b"",
    opts: bytes = b"",
) -> bytes:
    tcp = dpkt.tcp.TCP(
        sport=sport,
        dport=dport,
        seq=seq & _SEQ_MASK,
        ack=ack & _SEQ_MASK,
        flags=flags,
        win=win,
        opts=opts,
        data=payload,
    )
    tcp.off = 5 + len(opts) // 4
    return _frame(
        src,
        dst,
        src.ttl if ttl is None else ttl,
        src.next_id() if ip_id is None else ip_id,
        dpkt.ip.IP_PROTO_TCP,
        tcp,
    )


def udp_frame(src: _Node, dst: _Node, *, sport: int, dport: int, payload: bytes) -> bytes:
    udp = dpkt.udp.UDP(sport=sport, dport=dport, data=payload)
    udp.ulen = len(udp)
    return _frame(src, dst, src.ttl, src.next_id(), dpkt.ip.IP_PROTO_UDP, udp)


class _TcpSession:
    """Emits the segments of one TCP connection with consistent seq/ack."""

    def __init__(self, out, client, server, sport, dport, c_isn, s_isn):
        self._out = out
        self._ends = {True: (client, server, sport, dport), False: (server, client, dport, sport)}
        self._nxt = {True: c_isn, False: s_isn}

    def send(self, ts_us: int, from_client: bool, flags: int, payload: bytes = b"",
             opts: bytes = b"") -> None:
        src, dst, sport, dport = self._ends[from_client]
        ack = self._nxt[not from_client] if flags & _TCP_ACK else 0
        self._out.append((
            ts_us,
            tcp_frame(src, dst, sport=sport, dport=dport, seq=self._nxt[from_client],
                      ack=ack, flags=flags, win=src.win, payload=payload, opts=opts),
        ))
        advance = len(payload)
        if flags & (dpkt.tcp.TH_SYN | dpkt.tcp.TH_FIN):
            advance += 1
        self._nxt[from_client] = (self._nxt[from_client] + advance) & _SEQ_MASK


# --------------------------------------------------------------------------
# Application payloads
# --------------------------------------------------------------------------


def _mqtt_remaining_length(n: int) -> bytes:
    out = bytearray()
    while True:
        byte, n = n % 128, n // 128
        out.append(byte | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _mqtt_str(s: bytes) -> bytes:
    return len(s).to_bytes(2, "big") + s


def _mqtt(first_byte: int, body: bytes) -> bytes:
    return bytes([first_byte]) + _mqtt_remaining_length(len(body)) + body


def mqtt_connect(client_id: bytes, keepalive: int = 60) -> bytes:
    var_header = _mqtt_str(b"MQTT") + bytes([4, 0x02]) + keepalive.to_bytes(2, "big")
    return _mqtt(0x10, var_header + _mqtt_str(client_id))


MQTT_CONNACK = b"\x20\x02\x00\x00"
MQTT_DISCONNECT = b"\xe0\x00"


def mqtt_publish_qos1(topic: bytes, packet_id: int, message: bytes) -> bytes:
    return _mqtt(0x32, _mqtt_str(topic) + packet_id.to_bytes(2, "big") + message)


def mqtt_puback(packet_id: int) -> bytes:
    return b"\x40\x02" + packet_id.to_bytes(2, "big")


def tls_app_data(rng: random.Random, size: int) -> bytes:
    return b"\x17\x03\x03" + size.to_bytes(2, "big") + rng.randbytes(size)


def dns_query(txid: int, name: str) -> bytes:
    q = dpkt.dns.DNS(id=txid, op=dpkt.dns.DNS_RD, qd=[dpkt.dns.DNS.Q(name=name)])
    return bytes(q)


def dns_response(txid: int, name: str, addr: bytes, ttl: int) -> bytes:
    r = dpkt.dns.DNS(
        id=txid,
        op=dpkt.dns.DNS_QR | dpkt.dns.DNS_RD | dpkt.dns.DNS_RA,
        qd=[dpkt.dns.DNS.Q(name=name)],
        an=[dpkt.dns.DNS.RR(name=name, type=dpkt.dns.DNS_A, cls=dpkt.dns.DNS_IN,
                            ttl=ttl, ip=addr)],
    )
    return bytes(r)


# --------------------------------------------------------------------------
# Benign model
# --------------------------------------------------------------------------


@dataclass
class _Host:
    node: _Node
    name: bytes
    cloud: int  # index into the cloud endpoint list
    port: int  # next ephemeral port
    packet_id: int  # next MQTT packet identifier

    def next_port(self) -> int:
        port = self.port
        self.port = 32768 if self.port >= 60999 else self.port + 1
        return port

    def next_packet_id(self) -> int:
        pid = self.packet_id
        self.packet_id = 1 if self.packet_id >= 0xFFFF else self.packet_id + 1
        return pid


def _new_host(rng: random.Random, addr: str) -> _Host:
    node = _Node(
        ip=_ip_bytes(addr),
        mac=mac_for(addr),
        ttl=rng.choice((64, 64, 64, 255, 128)),  # Linux / lwIP / RTOS stacks
        win=rng.choice((5744, 14600, 29200, 64240)),
        ip_id=rng.getrandbits(16),
    )
    return _Host(
        node=node,
        name=f"dev-{addr.rsplit('.', 1)[1]}".encode(),
        cloud=rng.randrange(len(CLOUD_ENDPOINTS)),
        port=rng.randint(32768, 60999),
        packet_id=rng.randint(1, 0xFFFF),
    )


class _Servers:
    def __init__(self, rng: random.Random):
        gw_mac = mac_for(GATEWAY_IP)
        self.resolver = _Node(_ip_bytes(GATEWAY_IP), gw_mac, 64, 0, rng.getrandbits(16))
        self.broker = _Node(_ip_bytes(BROKER_IP), mac_for(BROKER_IP), 64, 65160,
                            rng.getrandbits(16))
        self.cloud = [
            (_Node(_ip_bytes(a), gw_mac, ttl, 65535, rng.getrandbits(16)), name, rtt)
            for a, name, ttl, rtt in CLOUD_ENDPOINTS
        ]


def _dns_exchange(rng, out, host: _Host, servers: _Servers, t: int, name: str,
                  addr: bytes) -> int:
    txid = rng.getrandbits(16)
    sport = host.next_port()
    out.append((t, udp_frame(host.node, servers.resolver, sport=sport, dport=DNS_PORT,
                             payload=dns_query(txid, name))))
    t += _us(rng.uniform(0.001, 0.015))
    out.append((t, udp_frame(servers.resolver, host.node, sport=DNS_PORT, dport=sport,
                             payload=dns_response(txid, name, addr, 300))))
    return t + _us(rng.uniform(0.0002, 0.002))


def _handshake(rng, sess: _TcpSession, t: int, rtt: float) -> int:
    sess.send(t, True, _TCP_SYN, opts=_MSS_OPTION)
    t += _us(rtt * rng.uniform(0.9, 1.2))
    sess.send(t, False, _TCP_SYN | _TCP_ACK, opts=_MSS_OPTION)
    t += _us(rng.uniform(0.0001, 0.0006))
    sess.send(t, True, _TCP_ACK)
    return t


def _teardown(rng, sess: _TcpSession, t: int, rtt: float) -> int:
    t += _us(rng.uniform(0.0001, 0.0005))
    sess.send(t, True, _TCP_FIN_ACK)
    t += _us(rtt * rng.uniform(0.9, 1.2))
    sess.send(t, False, _TCP_FIN_ACK)
    t += _us(rng.uniform(0.0001, 0.0006))
    sess.send(t, True, _TCP_ACK)
    return t


def _mqtt_session(rng, out, host: _Host, servers: _Servers, t: int) -> None:
    rtt = rng.uniform(0.0005, 0.003)
    sess = _TcpSession(out, host.node, servers.broker, host.next_port(), MQTT_PORT,
                       rng.getrandbits(32), rng.getrandbits(32))
    t = _handshake(rng, sess, t, rtt)
    t += _us(rng.uniform(0.0002, 0.002))
    sess.send(t, True, _TCP_PSH_ACK, mqtt_connect(host.name))
    t += _us(rtt * rng.uniform(0.9, 1.5))
    sess.send(t, False, _TCP_PSH_ACK, MQTT_CONNACK)
    topic = b"sensors/" + host.name + b"/telemetry"
    for _ in range(rng.randint(1, 3)):
        t += _us(rng.uniform(0.001, 0.030))
        pid = host.next_packet_id()
        reading = f'{{"t":{rng.uniform(15, 35):.1f},"h":{rng.randint(20, 80)}}}'
        sess.send(t, True, _TCP_PSH_ACK, mqtt_publish_qos1(topic, pid, reading.encode()))
        t += _us(rtt * rng.uniform(0.9, 1.5))
        sess.send(t, False, _TCP_PSH_ACK, mqtt_puback(pid))
    t += _us(rng.uniform(0.001, 0.020))
    sess.send(t, True, _TCP_PSH_ACK, MQTT_DISCONNECT)
    _teardown(rng, sess, t, rtt)


def _cloud_session(rng, out, host: _Host, servers: _Servers, t: int,
                   with_dns: bool) -> None:
    server, name, base_rtt = servers.cloud[host.cloud]
    if with_dns:
        t = _dns_exchange(rng, out, host, servers, t, name, server.ip)
    rtt = base_rtt * rng.uniform(0.9, 1.1)
    sess = _TcpSession(out, host.node, server, host.next_port(), HTTPS_PORT,
                       rng.getrandbits(32), rng.getrandbits(32))
    t = _handshake(rng, sess, t, rtt)
    for _ in range(rng.randint(1, 4)):
        t += _us(rng.uniform(0.0005, 0.020))
        sess.send(t, True, _TCP_PSH_ACK, tls_app_data(rng, rng.randint(60, 600)))
        t += _us(rtt * rng.uniform(1.0, 1.6))
        sess.send(t, False, _TCP_PSH_ACK, tls_app_data(rng, rng.randint(30, 1200)))
    _teardown(rng, sess, t, rtt)


def _session(rng, host: _Host, servers: _Servers, t: int, first: bool) -> list[Record]:
    out: list[Record] = []
    if rng.random() < 0.6:
        _mqtt_session(rng, out, host, servers, t)
    else:
        _cloud_session(rng, out, host, servers, t, with_dns=first or rng.random() < 0.5)
    return out


def generate_benign(
    rng: random.Random,
    *,
    hosts: int = 50,
    duration: float = 120.0,
    session_interval: float = 5.0,
    churn: float = 30.0,
    start: int = DEFAULT_START,
) -> list[Record]:
    """Benign IoT traffic as ``(ts_us, frame)`` records sorted by time.

    ``churn`` is the mean number of seconds between new devices joining
    (Poisson); 0 disables churn.
    """
    _require(1 <= hosts <= MAX_HOSTS, f"hosts must be in [1, {MAX_HOSTS}]")
    _require(duration > 0, "duration must be > 0")
    _require(session_interval > 0, "session_interval must be > 0")
    _require(churn >= 0, "churn must be >= 0")

    start_us = start * US_PER_S
    end_us = start_us + _us(duration)
    servers = _Servers(rng)

    # (join time in seconds from capture start, address)
    devices = [(0.0, f"{LAN_PREFIX}{FIRST_HOST_OCTET + i}") for i in range(hosts)]
    if churn > 0:
        t = rng.expovariate(1.0 / churn)
        while t < duration and len(devices) < hosts + MAX_CHURN:
            devices.append((t, f"{LAN_PREFIX}{FIRST_CHURN_OCTET + len(devices) - hosts}"))
            t += rng.expovariate(1.0 / churn)

    records: list[Record] = []
    for joined_at, addr in devices:
        host = _new_host(rng, addr)
        # Base hosts are already running; a joining device connects at once.
        t = joined_at if joined_at > 0 else rng.expovariate(1.0 / session_interval)
        first = True
        while t < duration:
            session = _session(rng, host, servers, start_us + _us(t), first)
            if session[-1][0] < end_us:
                records.extend(session)
            first = False
            t += rng.expovariate(1.0 / session_interval)

    records.sort(key=lambda r: r[0])  # stable: per-session order is preserved
    return records


# --------------------------------------------------------------------------
# Attack model
# --------------------------------------------------------------------------


def _attack_ttl(rng: random.Random) -> int:
    return rng.choice((64, 128, 255)) - rng.randint(3, 30)


def generate_attack(
    rng: random.Random,
    *,
    target: str = "192.168.1.50",
    dport: int = 80,
    pps: float = 2000.0,
    duration: float = 30.0,
    src_pool: int = 0,
    start: int = DEFAULT_START,
) -> list[Record]:
    """SYN flood as ``(ts_us, frame)`` records sorted by time.

    ``src_pool = 0`` spoofs a fresh random public source per packet;
    ``src_pool = N`` draws every packet from N fixed bot addresses.
    """
    _require(pps > 0, "pps must be > 0")
    _require(duration > 0, "duration must be > 0")
    _require(src_pool >= 0, "src_pool must be >= 0")
    _require(0 < dport < 65536, "dport must be in [1, 65535]")

    gw_mac = mac_for(GATEWAY_IP)
    victim = _Node(_ip_bytes(target), mac_for(target), 64, 0, 0)
    bots = []
    if src_pool:
        chosen: set[bytes] = set()
        while len(chosen) < src_pool:
            chosen.add(random_public_ipv4(rng))
        bots = [(ip, _attack_ttl(rng)) for ip in sorted(chosen)]

    start_us = start * US_PER_S
    records: list[Record] = []
    t = rng.expovariate(pps)
    while t < duration:
        if bots:
            src_ip, ttl = bots[rng.randrange(len(bots))]
        else:
            src_ip, ttl = random_public_ipv4(rng), _attack_ttl(rng)
        src = _Node(src_ip, gw_mac, ttl, 0, 0)
        frame = tcp_frame(
            src, victim,
            sport=rng.randint(1024, 65535),
            dport=dport,
            seq=rng.getrandbits(32),
            ack=0,
            flags=_TCP_SYN,
            win=rng.choice((512, 1024, 2048, 4096, 5840, 14600, 29200, 64240)),
            ip_id=rng.getrandbits(16),
        )
        records.append((start_us + int(t * US_PER_S), frame))
        t += rng.expovariate(pps)
    return records


# --------------------------------------------------------------------------
# I/O
# --------------------------------------------------------------------------


def write_pcap(path: str, records) -> None:
    """Write records as classic libpcap (DLT_EN10MB, microsecond timestamps)."""
    with open(path, "wb") as fh:
        writer = dpkt.pcap.Writer(fh, snaplen=65535, linktype=dpkt.pcap.DLT_EN10MB)
        for ts_us, frame in records:
            # An exact rational timestamp avoids float rounding at 1e9 s scale.
            writer.writepkt_time(frame, Fraction(ts_us, US_PER_S))


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _distinct_sources(records) -> int:
    return len({frame[26:30] for _, frame in records})  # IPv4 src after Ethernet


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


class _ParamError(ValueError):
    pass


def _require(cond: bool, message: str) -> None:
    if not cond:
        raise _ParamError(message)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m pds_tools.synth",
        description="Deterministic synthetic pcap generator (benign IoT / SYN flood).",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    def common(p):
        p.add_argument("--out", required=True, help="output pcap path")
        p.add_argument("--seed", type=int, required=True, help="PRNG seed")
        p.add_argument("--start", type=int, default=DEFAULT_START,
                       help="capture start, epoch seconds (default %(default)s)")

    b = sub.add_parser("benign", help="benign IoT traffic")
    common(b)
    b.add_argument("--hosts", type=int, default=50, help="IoT devices (default 50)")
    b.add_argument("--duration", type=float, default=120.0, help="seconds (default 120)")
    b.add_argument("--session-interval", type=float, default=5.0,
                   help="mean seconds between sessions per host (default 5)")
    b.add_argument("--churn", type=float, default=30.0,
                   help="mean seconds between new devices joining; 0 disables (default 30)")

    a = sub.add_parser("attack", help="SYN flood")
    common(a)
    a.add_argument("--target", default="192.168.1.50", help="victim IPv4 (default %(default)s)")
    a.add_argument("--dport", type=int, default=80, help="victim port (default 80)")
    a.add_argument("--pps", type=float, default=2000.0, help="mean packets/s (default 2000)")
    a.add_argument("--duration", type=float, default=30.0, help="seconds (default 30)")
    a.add_argument("--src-pool", type=int, default=0,
                   help="0 = spoofed random source per packet; N = N fixed bots (default 0)")
    return parser


def main(argv=None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    rng = random.Random(args.seed)
    try:
        if args.subcommand == "benign":
            params = {"hosts": args.hosts, "duration": args.duration,
                      "session_interval": args.session_interval, "churn": args.churn,
                      "start": args.start}
            records = generate_benign(rng, **params)
        else:
            _require(ipaddress.ip_address(args.target).version == 4, "target must be IPv4")
            params = {"target": args.target, "dport": args.dport, "pps": args.pps,
                      "duration": args.duration, "src_pool": args.src_pool,
                      "start": args.start}
            records = generate_attack(rng, **params)
        _require(bool(records), "no packets generated; increase duration or rate")
    except ValueError as exc:  # includes _ParamError and bad --target values
        parser.error(str(exc))

    write_pcap(args.out, records)
    meta = {
        "generator": GENERATOR,
        "version": __version__,
        "subcommand": args.subcommand,
        "seed": args.seed,
        "parameters": params,
        "packet_count": len(records),
        "distinct_src_ips": _distinct_sources(records),
        "first_ts_us": records[0][0],
        "last_ts_us": records[-1][0],
        "pcap_sha256": _sha256(args.out),
    }
    with open(args.out + ".meta.json", "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2, sort_keys=True)
        fh.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
