"""Tests for active-stretch compaction, attack insertion and scenario records."""

import numpy as np
import pytest

from pds_tools import scenario as sc

S = 1_000_000


def arr(xs, dt="i8"):
    return np.array(xs, dtype=dt)


def test_compact_drops_empty_windows_preserves_offsets():
    t = arr([0, 500_000, 3 * S + 200_000, 3 * S + 900_000, 7 * S])
    new, n = sc.compact_active_stretches(t, S)
    assert n == 3
    assert new.tolist() == [0, 500_000, S + 200_000, S + 900_000, 2 * S]


def test_compact_aligns_windows_to_first_event_not_to_zero():
    base = 12_345_678
    t = arr([base, base + 999_999, base + S, base + 10 * S + 3])
    new, n = sc.compact_active_stretches(t, S)
    assert n == 3
    assert new.tolist() == [0, 999_999, S, 2 * S + 3]


def test_compact_single_window_and_empty():
    new, n = sc.compact_active_stretches(arr([5, 6, 7]), S)
    assert n == 1 and new.tolist() == [0, 1, 2]
    new, n = sc.compact_active_stretches(arr([]), S)
    assert n == 0 and len(new) == 0


def test_compact_rejects_unsorted():
    with pytest.raises(ValueError):
        sc.compact_active_stretches(arr([5, 3]), S)


def test_compact_is_monotone_and_count_matches_unique_windows():
    rng = np.random.default_rng(0)
    t = np.sort(rng.integers(0, 10_000 * S, 5000)).astype("i8")
    new, n = sc.compact_active_stretches(t, S)
    assert np.all(np.diff(new) >= 0)
    assert n == len(np.unique((t - t[0]) // S))
    assert new[-1] < n * S


def test_merge_sorted_ties_background_first():
    bg_t = arr([10, 20, 30])
    at_t = arr([20, 25])
    t, src, atk = sc.merge_events(
        bg_t, arr([1, 2, 3], "u4"), at_t, arr([8, 9], "u4")
    )
    assert t.tolist() == [10, 20, 20, 25, 30]
    assert src.tolist() == [1, 2, 8, 9, 3]
    assert atk.tolist() == [0, 0, 1, 1, 0]


def test_merge_with_empty_sides():
    t, src, atk = sc.merge_events(arr([1, 2]), arr([1, 2], "u4"), arr([]), arr([], "u4"))
    assert atk.tolist() == [0, 0]
    t, src, atk = sc.merge_events(arr([]), arr([], "u4"), arr([1]), arr([4], "u4"))
    assert atk.tolist() == [1]


def test_build_scenario_inserts_attack_at_t0_on_grid():
    eval_start = 1000
    bg_t = arr([1000, 1000 + 5 * S, 1000 + 9 * S])
    bg_src = arr([1, 1, 2], "u4")
    att_c = arr([0, 10, S + 1], "i8")  # already compacted, starts at 0
    att_src = arr([100, 101, 100], "u4")
    t, src, atk = sc.insert_attack(
        bg_t, bg_src, att_c, att_src, eval_start=eval_start, t0_us=eval_start + 3 * S,
        T_us=S, eval_end=1000 + 9 * S + 1,
    )
    assert t.tolist() == sorted(t.tolist())
    assert atk.sum() == 3
    assert t[atk == 1].tolist() == [1000 + 3 * S, 1000 + 3 * S + 10, 1000 + 4 * S + 1]


def test_insert_attack_requires_grid_alignment():
    with pytest.raises(ValueError, match="grid"):
        sc.insert_attack(
            arr([0]), arr([1], "u4"), arr([0]), arr([2], "u4"),
            eval_start=0, t0_us=S // 2, T_us=S, eval_end=10 * S,
        )


def test_insert_attack_must_fit_inside_background():
    with pytest.raises(ValueError, match="fit"):
        sc.insert_attack(
            arr([0]), arr([1], "u4"), arr([0, 8 * S]), arr([2, 2], "u4"),
            eval_start=0, t0_us=3 * S, T_us=S, eval_end=10 * S,
        )
    with pytest.raises(ValueError):  # t0 before eval start
        sc.insert_attack(
            arr([0]), arr([1], "u4"), arr([0]), arr([2], "u4"),
            eval_start=5 * S, t0_us=0, T_us=S, eval_end=10 * S,
        )


def test_scenario_record_dtype_layout():
    assert sc.SCENARIO_DTYPE.itemsize == 16
    assert sc.SCENARIO_DTYPE.names == ("t_us", "src", "is_attack", "pad")


def test_build_background_only_scenario_dict():
    bg_t = arr([0, S + 1, 5 * S])
    bg_src = arr([1, 2, 1], "u4")
    sc_ev = sc.build_scenario(bg_t, bg_src, eval_start=0, eval_end=6 * S, T_us=S, theta_f=1)
    assert sc_ev["stats"].R.tolist() == [1, 1, 0, 0, 0, 1]
    assert sc_ev["stats"].label.sum() == 0
    assert sc_ev["n_windows"] == 6
    assert len(sc_ev["events"]) == 3
    assert sc_ev["events"].dtype == sc.SCENARIO_DTYPE


def test_build_attack_scenario_labels_windows():
    bg_t = arr([0, 8 * S])
    bg_src = arr([1, 1], "u4")
    att = arr([0, 5, S], "i8")
    out = sc.build_scenario(
        bg_t, bg_src, eval_start=0, eval_end=10 * S, T_us=S, theta_f=1,
        att_t_compact=att, att_src=arr([7, 8, 7], "u4"), t0_us=2 * S,
    )
    st = out["stats"]
    assert st.label.tolist() == [0, 0, 1, 1, 0, 0, 0, 0, 0, 0]
    assert st.n_attack.tolist()[2:4] == [2, 1]
    assert out["n_attack_windows"] == 2


def _ev(rows):
    from pds_tools import events as ev

    return np.array(rows, dtype=ev.EVENT_DTYPE)


def test_victim_of_most_targeted_destination():
    e = _ev([(1, 1, 9), (2, 2, 9), (3, 3, 7), (4, 4, 9), (5, 5, 8)])
    assert sc.victim_of(e, chunk=2) == (9, 3, 5)


def test_select_attack_events_modes():
    e = _ev([(1, 1, 9), (2, 2, 9), (3, 3, 7), (4, 4, 8)])
    sel, victim, count, total = sc.select_attack_events(e, "auto")
    assert len(sel) == 2 and victim == 9 and count == 2 and total == 4
    sel, victim, _, _ = sc.select_attack_events(e, "all")
    assert len(sel) == 4 and victim is None
    sel, victim, _, _ = sc.select_attack_events(e, "0.0.0.7")
    assert len(sel) == 1 and victim == 7
    # unsorted input is sorted (stable) by time
    e2 = _ev([(5, 1, 9), (2, 2, 9)])
    sel, *_ = sc.select_attack_events(e2, "auto")
    assert sel["t_us"].tolist() == [2, 5]


def test_attack_synthetic_block_read_from_sidecar(tmp_path):
    import json

    p = tmp_path / "a.bin"
    assert sc.attack_synthetic_block(p) is None  # no sidecar
    (tmp_path / "a.bin.json").write_text(json.dumps({"n_events": 3}))
    assert sc.attack_synthetic_block(p) is None  # real trace: no synthetic block
    block = {"kind": "random_source_syn_flood", "seed": 41}
    (tmp_path / "a.bin.json").write_text(json.dumps({"n_events": 3, "synthetic": block}))
    assert sc.attack_synthetic_block(p) == block
