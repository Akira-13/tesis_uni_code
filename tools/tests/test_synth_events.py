"""Tests for the synthetic random-source SYN flood generator."""

import json

import numpy as np
import pytest

from pds_tools import events as ev
from pds_tools import synth_events as se

VICTIM = "192.0.2.7"
US = 1_000_000


def _gen(rate=2000.0, duration=10.0, seed=1, start_us=0):
    chunks = list(se.iter_syn_flood(rate, duration, seed, VICTIM, start_us))
    return np.concatenate(chunks) if chunks else np.empty(0, dtype=ev.EVENT_DTYPE)


def test_count_is_close_to_rate_times_duration():
    out = _gen(rate=2000, duration=10)
    expected = 2000 * 10
    assert abs(len(out) - expected) < 5 * np.sqrt(expected)  # Poisson: sd = sqrt(mean)


def test_records_use_event_dtype_and_constant_victim():
    out = _gen()
    assert out.dtype == ev.EVENT_DTYPE
    assert np.all(out["dst"] == ev.ip_to_u32(VICTIM))


def test_times_sorted_and_inside_interval():
    start = 1_665_183_164_805_885
    out = _gen(rate=500, duration=7.5, start_us=start)
    t = out["t_us"]
    assert np.all(t[1:] >= t[:-1])
    assert t[0] >= start
    assert t[-1] < start + int(7.5 * US)  # half-open end


def test_poisson_counts_per_second_are_dispersed_like_poisson():
    out = _gen(rate=300, duration=200, seed=5)
    per_s = np.bincount(out["t_us"] // US, minlength=200)
    assert per_s.var() / per_s.mean() == pytest.approx(1.0, abs=0.35)


def test_sources_never_fall_in_excluded_ranges():
    rng = np.random.default_rng(0)
    s = se.random_public_sources(rng, 400_000).astype(np.int64)
    for lo, hi in se.EXCLUDED_RANGES:
        assert not np.any((s >= lo) & (s < hi))
    a = s >> 24
    assert not np.isin(a, [0, 10, 127]).any()
    assert a.max() < 224
    assert not np.any((s >> 16) == ev.ip_to_u32("169.254.0.0") >> 16)
    assert not np.any((s >> 20) == ev.ip_to_u32("172.16.0.0") >> 20)
    assert not np.any((s >> 16) == ev.ip_to_u32("192.168.0.0") >> 16)


def test_excluded_ranges_cover_the_documented_blocks():
    sizes = {lo: hi - lo for lo, hi in se.EXCLUDED_RANGES}
    assert sizes[ev.ip_to_u32("0.0.0.0")] == 2**24
    assert sizes[ev.ip_to_u32("10.0.0.0")] == 2**24
    assert sizes[ev.ip_to_u32("127.0.0.0")] == 2**24
    assert sizes[ev.ip_to_u32("169.254.0.0")] == 2**16
    assert sizes[ev.ip_to_u32("172.16.0.0")] == 2**20
    assert sizes[ev.ip_to_u32("192.168.0.0")] == 2**16
    assert sizes[ev.ip_to_u32("224.0.0.0")] == 2**32 - ev.ip_to_u32("224.0.0.0")


def test_sources_are_uniform_over_the_allowed_space():
    n = 600_000
    s = se.random_public_sources(np.random.default_rng(3), n).astype(np.int64)
    excluded = 3 * 2**24 + 2**16 + 2**20 + 2**16 + 2**29
    allowed = 2**32 - excluded
    # Addresses 128.0.0.0 - 191.255.255.255 minus 169.254/16 and none other.
    in_block = ((s >= ev.ip_to_u32("128.0.0.0")) & (s < ev.ip_to_u32("192.0.0.0"))).mean()
    expect = (64 * 2**24 - 2**16) / allowed
    assert in_block == pytest.approx(expect, abs=5 * np.sqrt(expect * (1 - expect) / n))


def test_random_public_sources_empty():
    assert len(se.random_public_sources(np.random.default_rng(0), 0)) == 0


def test_deterministic_per_seed_and_seed_matters():
    a, b, c = _gen(seed=11), _gen(seed=11), _gen(seed=12)
    assert np.array_equal(a, b)
    assert not (len(a) == len(c) and np.array_equal(a, c))


def test_fresh_source_per_packet_distinct_fraction_near_one():
    out = _gen(rate=500, duration=4, seed=9)  # ~2000 events over ~3.7e9 addresses
    assert len(np.unique(out["src"])) / len(out) > 0.999


def test_invalid_parameters_rejected():
    for rate, dur in [(0, 1), (-5, 1), (10, 0), (10, -1)]:
        with pytest.raises(ValueError):
            list(se.iter_syn_flood(rate, dur, 0, VICTIM))


def test_generate_writes_events_and_sidecar(tmp_path):
    path = tmp_path / "flood.bin"
    meta = se.generate(path, rate=400, duration=5, seed=4, victim=VICTIM, start_us=123)
    arr = ev.read_events(path)
    assert len(arr) == meta["n_events"]
    side = json.loads((tmp_path / "flood.bin.json").read_text())
    syn = side["synthetic"]
    assert side["n_events"] == len(arr)
    assert syn["seed"] == 4 and syn["rate_syn_per_s"] == 400 and syn["duration_s"] == 5
    assert syn["victim"] == VICTIM and syn["arrival"] == "poisson"
    assert syn["start_us"] == 123
    assert arr["t_us"][0] >= 123


def test_cli_main(tmp_path):
    out = tmp_path / "e.bin"
    rc = se.main(["--rate", "100", "--duration", "3", "--seed", "2", "--victim", VICTIM,
                  "--out", str(out)])
    assert rc == 0 and len(ev.read_events(out)) > 0
