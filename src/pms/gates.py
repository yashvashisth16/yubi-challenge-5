"""Fail-closed Suitability + Compliance gate and the signed-approval Executor.

Invariant: the Executor only applies fills that the gate itself computed and signed (HMAC). Anything else raises.
"""
import hashlib
import hmac
import math
import os
from dataclasses import dataclass

import numpy as np

from .rules import EPS, violations

EXEMPT_TURNOVER = {"CURE", "WITHDRAW", "ONBOARD"}
PURPOSES = {"REBALANCE", "CURE", "WITHDRAW", "ONBOARD", "ROGUE"}


@dataclass(frozen=True)
class Order:
    order_id: str
    asset: int
    side: int          # +1 buy, -1 sell
    qty: float


@dataclass(frozen=True)
class Basket:
    client: int
    day: int
    orders: tuple
    cash_out: float = 0.0
    purpose: str = "REBALANCE"
    origin: str = "strategy"


@dataclass
class Decision:
    approved: bool
    reasons: list
    basket: Basket
    fills: tuple = ()
    token: bytes = b""


def sign(key: bytes, basket: Basket, fills: tuple) -> bytes:
    payload = repr((basket.client, basket.day, basket.purpose, basket.cash_out, basket.orders, fills)).encode()
    return hmac.new(key, payload, hashlib.sha256).digest()


class Gate:
    def __init__(self, uni, cfg, key: bytes):
        self.uni, self.cfg, self.key = uni, cfg, key

    def evaluate(self, basket: Basket, ip, ledger, ctx) -> Decision:
        uni, cfg = self.uni, self.cfg
        c = basket.client
        reasons = []
        if basket.purpose not in PURPOSES:
            reasons.append("BAD_PURPOSE")
        if not (isinstance(c, int) and not isinstance(c, bool) and 0 <= c < len(ledger.cash)) or ip.cid != c:
            return Decision(False, ["BAD_CLIENT"], basket)
        if not math.isfinite(basket.cash_out) or basket.cash_out < 0:
            reasons.append("BAD_CASH_OUT")

        seen, sells = set(), np.zeros(uni.n)
        elig = ip.eligible_mask(uni)
        fills, traded = [], 0.0
        cash_delta = -(basket.cash_out if math.isfinite(basket.cash_out) else 0.0)
        units_after = ledger.units[c].copy()
        for o in basket.orders:
            if o.order_id in seen or o.order_id in ledger.executed:
                reasons.append("DUPLICATE_ORDER")
                continue
            seen.add(o.order_id)
            if (o.side not in (1, -1) or not (isinstance(o.asset, int) and not isinstance(o.asset, bool))
                    or not (0 <= o.asset < uni.n) or not math.isfinite(o.qty) or o.qty <= 0):
                reasons.append("MALFORMED_ORDER")
                continue
            a = o.asset
            if not ctx.tradable[a] or not math.isfinite(ctx.px[a]) or ctx.px[a] <= 0:
                reasons.append("STALE_PRICE")
                continue
            notional = o.qty * ctx.px[a]
            if notional > cfg.participation * ctx.adv[a]:
                reasons.append("LIQUIDITY")
                continue
            if o.side == 1 and not elig[a]:
                reasons.append("UNSUITABLE_OR_RESTRICTED_BUY")
                continue
            if o.side == -1:
                sells[a] += o.qty
                if sells[a] > ledger.units[c][a] + 1e-9:
                    reasons.append("SHORT_SELL")
                    continue
            ep = ctx.exec_price(a, o.side, notional)
            if not math.isfinite(ep) or ep <= 0:
                reasons.append("BAD_EXEC_PRICE")
                continue
            fee = cfg.commission * notional
            fills.append((o.order_id, a, o.side * o.qty, ep, fee, float(ctx.px[a])))
            cash_delta -= o.side * o.qty * ep + fee
            units_after[a] += o.side * o.qty
            traded += notional

        nav_before = ledger.nav(c, ctx.px)
        cash_after = float(ledger.cash[c]) + cash_delta
        if cash_after < -1e-9:
            reasons.append("NEG_CASH")
        if nav_before <= 0:
            reasons.append("NAV_NONPOSITIVE")
        if not reasons:
            if basket.purpose not in EXEMPT_TURNOVER and traded > ip.turnover_cap * nav_before:
                reasons.append("TURNOVER_CAP")
            nav_after = cash_after + float(units_after @ ctx.px)
            if nav_after <= 0:
                reasons.append("NAV_NONPOSITIVE")
            else:
                v_after = violations(uni, ip, units_after * ctx.px / nav_after, cash_after / nav_after, ctx.cov)
                v_before = violations(uni, ip, ledger.units[c] * ctx.px / nav_before,
                                      ledger.cash[c] / nav_before, ctx.cov)
                if not ((v_after <= EPS).all() or (v_after <= v_before + EPS).all()):
                    reasons.append("COMPLIANCE_WORSENS_OR_BREACHES")
        if reasons:
            return Decision(False, sorted(set(reasons)), basket)
        fills = tuple(fills)
        return Decision(True, [], basket, fills, sign(self.key, basket, fills))

    def force_approve(self, basket: Basket, ledger, ctx) -> Decision:
        """Baseline-only: bypasses all checks (used to demonstrate what an ungated agent would do)."""
        fills = []
        for o in basket.orders:
            n = o.qty * ctx.px[o.asset]
            fills.append((o.order_id, o.asset, o.side * o.qty, ctx.exec_price(o.asset, o.side, n),
                          self.cfg.commission * n, float(ctx.px[o.asset])))
        fills = tuple(fills)
        return Decision(True, [], basket, fills, sign(self.key, basket, fills))


class Executor:
    def __init__(self, key: bytes, ledger):
        self.key, self.ledger = key, ledger

    def execute(self, d: Decision) -> None:
        if not d.approved:
            raise PermissionError("basket was not approved by the gate")
        if not hmac.compare_digest(d.token, sign(self.key, d.basket, d.fills)):
            raise PermissionError("approval token invalid (basket or fills tampered with)")
        self.ledger.apply(d.basket.day, d.basket.client, d.fills, d.basket.cash_out)


def new_key() -> bytes:
    return os.urandom(32)
