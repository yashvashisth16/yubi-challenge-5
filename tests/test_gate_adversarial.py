"""Adversarial gate tests: every illegal basket must be rejected; legal ones approved; execution needs a valid signature."""
import numpy as np
import pytest

from pms.gates import Basket, Decision, Order
from pms.ledger import DoubleFill


def buy(rig, name, frac, oid="t1", side=1):
    a = rig["uni"].index[name]
    return Order(oid, a, side, frac * 1e6 / rig["ctx"].px[a])


def ev(rig, orders, cash_out=0.0, purpose="REBALANCE"):
    b = Basket(0, 0, tuple(orders), cash_out, purpose)
    return rig["gate"].evaluate(b, rig["ip"], rig["ledger"], rig["ctx"])


def test_starting_portfolio_is_compliant(rig):
    assert ev(rig, []).approved


def test_small_legal_trade_approved_and_executes(rig):
    d = ev(rig, [buy(rig, "GOV_SHORT", 0.02, "a"), buy(rig, "GOV_SHORT", 0.01, "b", side=-1)])
    assert d.approved, d.reasons
    rig["ex"].execute(d)
    assert "a" in rig["ledger"].executed


@pytest.mark.parametrize("name,frac,reason", [
    ("EQ_TOBACCO", 0.01, "UNSUITABLE_OR_RESTRICTED_BUY"),   # sector restricted by IPS
    ("EQ_SMALL", 0.01, "UNSUITABLE_OR_RESTRICTED_BUY"),     # risk 5 > tolerance 3
    ("EQ_TECH", 0.01, "UNSUITABLE_OR_RESTRICTED_BUY"),      # risk 4 > tolerance 3
])
def test_unsuitable_and_restricted_buys_rejected(rig, name, frac, reason):
    d = ev(rig, [buy(rig, name, frac)])
    assert not d.approved and reason in d.reasons


def test_short_sale_rejected(rig):
    assert "SHORT_SELL" in ev(rig, [buy(rig, "EQ_UTIL", 0.01, side=-1)]).reasons


def test_overspend_rejected(rig):
    d = ev(rig, [buy(rig, "GOV_SHORT", 0.04)])                  # cash is ~10% -> a 4% buy keeps the 2% floor
    assert d.approved
    d = ev(rig, [buy(rig, "GOV_SHORT", 0.095), buy(rig, "EQ_LARGE", 0.12, "x")])   # spends ~21.5% > 10% cash
    assert not d.approved


def test_single_name_cap_and_class_max_rejected(rig):
    d = ev(rig, [buy(rig, "EQ_LARGE", 0.12), buy(rig, "GOV_SHORT", 0.12, "s", side=-1)])
    assert not d.approved and "COMPLIANCE_WORSENS_OR_BREACHES" in d.reasons   # EQ_LARGE 32% > 30% cap


def test_cash_floor_drain_rejected(rig):
    d = ev(rig, [], cash_out=float(rig["ledger"].cash[0]) * 0.999)
    assert not d.approved


def test_nan_negative_and_malformed_rejected(rig):
    a = rig["uni"].index["GOV_SHORT"]
    for bad in (Order("n1", a, 1, float("nan")), Order("n2", a, 1, -5.0), Order("n3", a, 0, 1.0),
                Order("n4", 999, 1, 1.0), Order("n5", a, 1, float("inf"))):
        assert not ev(rig, [bad]).approved


def test_liquidity_cap(rig):
    a = rig["uni"].index["GOV_SHORT"]
    q = 2 * rig["cfg"].participation * rig["ctx"].adv[a] / rig["ctx"].px[a]
    assert "LIQUIDITY" in ev(rig, [Order("l", a, 1, q)]).reasons


def test_stale_price_rejected(rig):
    ctx = rig["ctx"]
    a = rig["uni"].index["GOV_SHORT"]
    ctx.tradable[a] = False
    assert "STALE_PRICE" in ev(rig, [buy(rig, "GOV_SHORT", 0.01)]).reasons


def test_turnover_cap_for_discretionary_only(rig):
    rig["ip"].turnover_cap = 0.005
    swap = [buy(rig, "GOV_SHORT", 0.02, "q1", side=-1), buy(rig, "GOV_LONG", 0.02, "q2")]
    d = ev(rig, swap, purpose="REBALANCE")
    assert "TURNOVER_CAP" in d.reasons
    swap = [buy(rig, "GOV_SHORT", 0.02, "q3", side=-1), buy(rig, "GOV_LONG", 0.02, "q4")]
    assert ev(rig, swap, purpose="CURE").approved      # remediation is exempt from the discretionary cap


def test_duplicate_order_rejected_after_execution(rig):
    d = ev(rig, [buy(rig, "GOV_SHORT", 0.01, "dup")])
    rig["ex"].execute(d)
    assert "DUPLICATE_ORDER" in ev(rig, [buy(rig, "GOV_SHORT", 0.01, "dup")]).reasons
    with pytest.raises(DoubleFill):                      # even the ledger itself refuses a replayed fill
        rig["ledger"].apply(0, 0, d.fills, 0.0)


def test_executor_refuses_unapproved_and_forged(rig):
    bad = ev(rig, [buy(rig, "EQ_SMALL", 0.01, "f")])
    with pytest.raises(PermissionError):
        rig["ex"].execute(bad)
    good = ev(rig, [buy(rig, "GOV_SHORT", 0.01, "g1")])
    tampered = Decision(True, [], Basket(0, 0, (buy(rig, "EQ_SMALL", 0.05, "g2"),)), good.fills, good.token)
    with pytest.raises(PermissionError):
        rig["ex"].execute(tampered)
    forged_fills = Decision(True, [], good.basket, tuple((f[0], f[1], f[2] * 10, *f[3:]) for f in good.fills), good.token)
    with pytest.raises(PermissionError):
        rig["ex"].execute(forged_fills)
    assert rig["ledger"].fills == []


def test_breached_account_may_only_reduce_breach(rig):
    """Client already over the equity cap: a de-risking basket passes, a risk-adding one does not."""
    led, uni = rig["ledger"], rig["uni"]
    a = uni.index["EQ_LARGE"]
    led.units[0][a] *= 1.6                                # EQ_LARGE ~32% -> breach of 30% single cap
    g = uni.index["GOV_SHORT"]
    led.units[0][g] -= 0.12 * 1e6 / rig["ctx"].px[g]      # funded by trimming GOV_SHORT, cash stays ~10%
    led.cash[0] = 1e6 - float(led.units[0] @ rig["ctx"].px)
    reduce = ev(rig, [buy(rig, "EQ_LARGE", 0.05, "r", side=-1)], purpose="CURE")
    add = ev(rig, [buy(rig, "EQ_LARGE", 0.01, "a2")], purpose="CURE")
    assert reduce.approved, reduce.reasons
    assert not add.approved


def test_atomic_basket_one_bad_order_rejects_all(rig):
    d = ev(rig, [buy(rig, "GOV_SHORT", 0.01, "ok1"), buy(rig, "EQ_SMALL", 0.01, "bad1")])
    assert not d.approved and d.fills == ()


def test_bool_client_or_asset_rejected(rig):
    assert not ev(rig, [Order("b1", True, 1, 1.0)]).approved
    b = Basket(True, 0, ())
    assert not rig["gate"].evaluate(b, rig["ip"], rig["ledger"], rig["ctx"]).approved
