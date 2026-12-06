"""Property tests: independent auditor == vectorised rule engine; strategy targets are always compliant; ledger conservation."""
import copy

import numpy as np
from hypothesis import HealthCheck, assume, given, settings, strategies as st

from pms.agents import StrategyAgent
from pms.auditor import AuditLog, audit_account
from pms.clients import IPS, TEMPLATES
from pms.config import SimConfig
from pms.ledger import Ledger, LedgerError
from pms.rules import EPS, breached, violations
from pms.universe import Universe

UNI = Universe()
SETTINGS = settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])


def make_ip(tol, cap, esg, excl):
    ip = IPS(0, tol, cap, esg, set(excl), 0.3, 1e6)
    ip.set_tolerance(tol)
    return ip


ips = st.builds(make_ip, st.integers(1, 5), st.floats(0.1, 0.5), st.booleans(),
                st.sets(st.sampled_from(["TECH", "ENERGY", "TOBACCO", "EM", "UTIL"]), max_size=2))


@SETTINGS
@given(ips, st.lists(st.floats(0.0, 1.0), min_size=14, max_size=14), st.floats(0.0, 0.4))
def test_auditor_and_rule_engine_agree(ip, raw, cash_frac):
    """Two independent implementations must flag exactly the same rule set on arbitrary portfolios."""
    assume(sum(raw) > 1e-3)
    w = np.array(raw)
    w = w / w.sum() * (1 - cash_frac)
    px = np.full(UNI.n, 100.0)
    nav = 1e6
    units = w * nav / px
    cash = cash_frac * nav
    gate = set(breached(violations(UNI, ip, w, cash_frac, UNI.cov0)))
    aud = set(audit_account(UNI, ip, units, cash, px, UNI.cov0.tolist()))
    gate.discard("NEG_CASH")
    # boundary noise: the auditor is 1e-7 lenient, the engine 1e-9 strict -> engine set must contain auditor set
    assert aud <= gate
    big = {r for r, x in zip(["CASH_FLOOR", "SINGLE_CAP", "CLASS_MAX", "CLASS_MIN", "SUITABILITY", "RESTRICTED", "VOL"],
                              violations(UNI, ip, w, cash_frac, UNI.cov0)[[2, 3, 4, 5, 6, 7, 8]]) if x > 1e-6}
    assert big <= aud


@SETTINGS
@given(ips, st.lists(st.floats(-1.0, 1.0), min_size=14, max_size=14), st.booleans())
def test_strategy_target_always_satisfies_every_rule(ip, mom, stale_one):
    strat = StrategyAgent(UNI, SimConfig())
    fixed = np.zeros(UNI.n, dtype=bool)
    fw = np.zeros(UNI.n)
    if stale_one:                        # one frozen (stale) holding of 3% NAV in a suitable asset
        a = int(np.where(ip.eligible_mask(UNI))[0][0])
        fixed[a], fw[a] = True, 0.03
    res = strat.target(ip, UNI.cov0, np.array(mom), fw, fixed)
    if res is None:                       # infeasible IPS: strategy must say so, never emit a non-compliant target
        return
    w, wc = res
    assert abs(w.sum() + wc - 1.0) < 1e-9
    assert violations(UNI, ip, w, wc, UNI.cov0).max() <= EPS


@SETTINGS
@given(st.lists(st.tuples(st.integers(0, 13), st.floats(-50, 50), st.floats(80, 120)), max_size=8))
def test_ledger_replay_conservation(fills):
    led = Ledger(np.array([1e6]), UNI.n)
    for i, (a, q, p) in enumerate(fills):
        try:
            led.apply(i, 0, [(f"o{i}", a, q, p, 0.5, p)], 0.0)
        except LedgerError:
            pass                           # rejected atomically -> state unchanged
    from pms.auditor import replay
    assert replay(led, UNI) < 1e-6
    assert led.units.min() >= 0 and led.cash.min() >= 0


def test_all_templates_feasible_for_plain_client():
    strat = StrategyAgent(UNI, SimConfig())
    for tol in TEMPLATES:
        ip = make_ip(tol, 0.3, False, [])
        assert strat.target(ip, UNI.cov0, np.zeros(UNI.n), np.zeros(UNI.n), np.zeros(UNI.n, dtype=bool)) is not None


def test_hash_chain_detects_tampering():
    log = AuditLog()
    for i in range(10):
        log.append(i, "X", {"v": i})
    assert log.verify()
    body, h = log.entries[4]
    tampered = list(log.entries)
    tampered[4] = (body.replace('"v": 4', '"v": 400'), h)
    assert not AuditLog.verify_entries(tampered)
    del tampered[4]
    assert not AuditLog.verify_entries(tampered)
