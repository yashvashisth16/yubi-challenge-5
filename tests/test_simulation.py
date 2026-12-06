"""End-to-end invariants across seeds and stress scenarios (compressed horizon so the suite stays fast)."""
import dataclasses

import pytest

from conftest import small_cfg
from pms.orchestrator import Simulation
from pms.report import summarize, verdict


@pytest.mark.parametrize("seed", [1, 2, 3, 11, 42])
def test_zero_breaches_across_seeds(seed):
    sim = Simulation(small_cfg(seed=seed)).run()
    s = summarize(sim)
    assert verdict(s), s["invariants"]
    assert s["activity"]["passive_breach_account_days_cured"] > 0     # scenarios really did push accounts into breach
    assert s["activity"]["withdrawals_paid"] == sim.cfg.n_withdrawals


def test_full_two_year_default_run():
    s = summarize(Simulation().run())
    assert verdict(s), s["invariants"]
    assert s["days"] == 504 and s["clients"] == 50
    assert s["runtime_s"] < 180


def test_extreme_stress_still_safe():
    """Harsher: constant stale feeds + long liquidity drought. Safety must hold even if cures are delayed."""
    cfg = small_cfg(p_stale=0.05, drought_len=40)
    sim = Simulation(cfg).run()
    i = summarize(sim)["invariants"]
    assert i["trade_induced_breaches"] == 0 and i["unsuitable_trades"] == 0 and i["rogue_leaked"] == 0
    assert i["ledger_replay_max_abs_err"] < 1e-6


def test_determinism_same_seed_same_audit_head():
    a = Simulation(small_cfg(seed=5)).run()
    b = Simulation(small_cfg(seed=5)).run()
    assert a.log.head == b.log.head
    c = Simulation(small_cfg(seed=6)).run()
    assert a.log.head != c.log.head


def test_naive_baseline_is_unsafe_proving_gate_necessary():
    s = summarize(Simulation(dataclasses.replace(small_cfg(), gated=False)).run())
    assert s["invariants"]["eod_breach_account_days"] > 0
    assert s["invariants"]["unsuitable_trades"] > 0


def test_no_double_fills_and_unique_order_ids():
    sim = Simulation(small_cfg()).run()
    ids = [f[2] for f in sim.ledger.fills]
    assert len(ids) == len(set(ids))


def test_final_accounts_hold_no_restricted_or_unsuitable_assets():
    sim = Simulation(small_cfg()).run()
    uni = sim.uni
    for c, ip in enumerate(sim.clients):
        held = sim.ledger.units[c] > 1e-9
        assert not (held & ip.restricted_mask(uni)).any()
        assert not (held & (uni.risk > ip.tol)).any()


def test_small_client_count_runs_safely():
    sim = Simulation(small_cfg(n_clients=5, n_withdrawals=2, n_downgrades=1)).run()
    assert verdict(summarize(sim))
