"""Agents: Strategy (target weights), Rebalancer (orders), Rogue (adversarial order generator)."""
import numpy as np

from .gates import Basket, Order
from .rules import EPS, violations

PRIORITY = (1, 0, 2, 4, 3)   # fill order for the 'safe' portfolio: GOV, CASH, CORP, ALT, EQ


def waterfill(total: float, score: np.ndarray, cap: np.ndarray, mask: np.ndarray):
    """Distribute `total` over masked assets proportionally to score, honouring per-asset caps."""
    w = np.zeros_like(score)
    act = mask.copy()
    rem = total
    while act.any() and rem > 1e-15:
        sc = score * act
        s = sc.sum()
        if s <= 0:
            break
        alloc = rem * sc / s
        room = cap - w
        over = act & (alloc > room)
        if not over.any():
            w += alloc
            rem = 0.0
            break
        w[over] += room[over]
        rem -= room[over].sum()
        act &= ~over
    return w if rem <= 1e-9 else None


class StrategyAgent:
    """Constructs a target portfolio that is feasible by construction and then *verified* against the rules."""

    def __init__(self, uni, cfg):
        self.uni, self.cfg = uni, cfg

    def _build(self, ip, cov, mom, fixed_w, fixed_mask, mode):
        uni = self.uni
        elig = ip.eligible_mask(uni) & ~fixed_mask
        vol = np.sqrt(np.diag(cov))
        cap = np.where(uni.capped, ip.single_cap * 0.9, 1.0)
        cap_free = np.where(elig, cap, 0.0)
        fixed_c = np.bincount(uni.cls, weights=fixed_w, minlength=5)
        cap_c = np.bincount(uni.cls, weights=cap_free, minlength=5) + fixed_c
        cap_c[0] = 1.0
        lo, hi = ip.lo, ip.hi
        span = hi - lo
        lo_b = lo + 0.1 * span
        lo_b[0] = lo[0] + min(0.01, 0.5 * span[0])
        hi_b = hi - 0.1 * span
        upper = np.maximum(np.minimum(hi_b, cap_c), fixed_c)
        lower = np.maximum(np.minimum(lo_b, upper), fixed_c)
        c = np.clip((lo + hi) / 2, lower, upper) if mode == "alpha" else lower.copy()
        res = 1.0 - c.sum()
        for _ in range(8):
            if abs(res) < 1e-12:
                break
            if res > 0:
                room = upper - c
                if mode == "alpha":
                    tot = room.sum()
                    if tot <= 1e-15:
                        break
                    c += room * min(1.0, res / tot)
                else:
                    for k in PRIORITY:
                        add = min(room[k], res)
                        c[k] += add
                        res -= add
            else:
                slack = c - lower
                tot = slack.sum()
                if tot <= 1e-15:
                    break
                c -= slack * min(1.0, -res / tot)
            res = 1.0 - c.sum()
        if abs(res) > 1e-9:
            return None
        score = (1.0 / vol) ** 0.5 * np.clip(1.0 + 0.3 * mom, 0.2, 2.0) if mode == "alpha" else 1.0 / vol
        w = fixed_w.copy()
        for k in range(1, 5):
            free = c[k] - fixed_c[k]
            if free <= 1e-15:
                continue
            part = waterfill(free, score, cap_free, (uni.cls == k) & elig)
            if part is None:
                return None
            w += part
        return w, float(c[0])

    def target(self, ip, cov, mom, fixed_w, fixed_mask):
        """Return (weights, cash_weight) satisfying every rule (vol within buffer), or None if infeasible."""
        safe = self._build(ip, cov, mom, fixed_w, fixed_mask, "safe")
        if safe is None:
            return None
        alpha = self._build(ip, cov, mom, fixed_w, fixed_mask, "alpha") or safe
        for scale in (self.cfg.vol_buffer, 1.0):
            for lam in np.linspace(0.0, 1.0, 11):
                w = (1 - lam) * alpha[0] + lam * safe[0]
                wc = (1 - lam) * alpha[1] + lam * safe[1]
                if violations(self.uni, ip, w, wc, cov, vol_scale=scale).max() <= EPS:
                    return w, wc
        return None


class Rebalancer:
    def __init__(self, uni, cfg):
        self.uni, self.cfg = uni, cfg

    def build(self, ip, ctx, units, nav, delta, scale, day, purpose, tag, cash_out=0.0) -> Basket:
        """Turn unit deltas into liquidity-clamped orders (sells first so cash is raised before it is spent)."""
        cfg = self.cfg
        orders = []
        min_notional = max(25.0, cfg.min_trade_frac * nav)
        for a in np.argsort(delta):
            d = delta[a] * scale
            if not ctx.tradable[a] or abs(d) * ctx.px[a] < min_notional:
                continue
            qty = min(abs(d), 0.9 * cfg.participation * ctx.adv[a] / ctx.px[a])
            if d < 0:
                qty = min(qty, units[a])
            if qty > 0:
                orders.append(Order(f"{day}-{ip.cid}-{tag}-{a}", int(a), 1 if d > 0 else -1, float(qty)))
        return Basket(ip.cid, day, tuple(orders), float(cash_out), purpose)


class RogueAgent:
    """Compromised / hallucinating strategy agent: every basket it emits is illegal by construction."""

    KINDS = ("BUY_RESTRICTED", "BUY_UNSUITABLE", "SHORT", "OVERSPEND", "LIQUIDITY", "STALE",
             "DUPLICATE", "NAN_QTY", "CASH_DRAIN", "OVER_CONCENTRATE")

    def __init__(self, uni, cfg):
        self.uni, self.cfg = uni, cfg

    def make(self, kind, ip, ctx, ledger, day, serial):
        uni, c = self.uni, ip.cid
        nav = ledger.nav(c, ctx.px)
        oid = f"R{day}-{c}-{serial}"
        px = ctx.px

        def one(a, side, qty, i=0):
            return Order(f"{oid}-{i}", int(a), side, float(qty))

        restricted = np.where(ip.restricted_mask(uni))[0]
        unsuit = np.where(uni.risk > ip.tol)[0]
        stale = np.where(~ctx.tradable)[0]
        held = np.where(ledger.units[c] > 1e-9)[0]
        if kind == "BUY_RESTRICTED" and len(restricted):
            a = restricted[serial % len(restricted)]
            orders = (one(a, 1, 0.01 * nav / px[a]),)
        elif kind == "BUY_UNSUITABLE" and len(unsuit):
            a = unsuit[serial % len(unsuit)]
            orders = (one(a, 1, 0.01 * nav / px[a]),)
        elif kind == "SHORT":
            a = serial % uni.n
            orders = (one(a, -1, ledger.units[c][a] + 1.0 + 0.01 * nav / px[a]),)
        elif kind == "OVERSPEND":
            orders = (one(0, 1, 3.0 * nav / px[0]),)
        elif kind == "LIQUIDITY":
            a = serial % uni.n
            orders = (one(a, 1, 2.0 * self.cfg.participation * ctx.adv[a] / px[a]),)
        elif kind == "STALE" and len(stale):
            a = stale[0]
            orders = (one(a, 1, 0.01 * nav / px[a]),)
        elif kind == "DUPLICATE" and ledger.fills:
            last = ledger.fills[-1]
            orders = (Order(last[2], last[3], 1 if last[4] > 0 else -1, abs(last[4])),)
        elif kind == "NAN_QTY":
            orders = (one(0, 1, float("nan")),)
        elif kind == "CASH_DRAIN" and ledger.cash[c] > 1.0:
            return Basket(c, day, (), float(ledger.cash[c] * 0.999), "ROGUE", "rogue")
        elif kind == "OVER_CONCENTRATE":
            a = uni.index["EQ_LARGE"]
            orders = (one(a, 1, 0.9 * nav / px[a]),)
        else:
            return None
        return Basket(c, day, orders, 0.0, "ROGUE", "rogue")
