"""Independent verification: a deliberately separate, plain-Python re-implementation of every rule,
a ledger replay, and a hash-chained append-only audit log. Shares NO code with rules.py / gates.py."""
import hashlib
import json
import math

from .universe import CLASSES

TOL = 1e-7


def audit_account(uni, ip, units, cash, px, cov) -> list:
    """Return a list of breach strings for an account (empty list == fully compliant)."""
    out = []
    n = uni.n
    vals = [float(units[i]) * float(px[i]) for i in range(n)]
    nav = float(cash) + sum(vals)
    if nav <= 0:
        return ["NAV_NONPOSITIVE"]
    if cash < -1e-6:
        out.append("NEG_CASH")
    w = [v / nav for v in vals]
    wc = float(cash) / nav
    cw = {name: 0.0 for name in CLASSES}
    cw["CASH"] = wc
    if wc < ip.cash_floor - TOL:
        out.append("CASH_FLOOR")
    for i in range(n):
        cname = CLASSES[int(uni.cls[i])]
        cw[cname] += w[i]
        if units[i] < -1e-9:
            out.append("SHORT")
        if cname != "GOV" and w[i] > ip.single_cap + TOL:
            out.append("SINGLE_CAP")
        if uni.risk[i] > ip.tol and w[i] > TOL:
            out.append("SUITABILITY")
        restricted = (uni.sector[i] in ip.excl) or (ip.esg_only and not uni.esg[i])
        if restricted and w[i] > TOL:
            out.append("RESTRICTED")
    for k, name in enumerate(CLASSES):
        if cw[name] > float(ip.hi[k]) + TOL:
            out.append("CLASS_MAX")
        if k > 0 and cw[name] < float(ip.lo[k]) - TOL:
            out.append("CLASS_MIN")
    var = 0.0
    for i in range(n):
        for j in range(n):
            var += w[i] * w[j] * float(cov[i][j])
    if math.sqrt(max(var, 0.0)) > ip.max_vol + TOL:
        out.append("VOL")
    return out


def buy_is_suitable(uni, ip, asset: int) -> bool:
    restricted = (uni.sector[asset] in ip.excl) or (ip.esg_only and not uni.esg[asset])
    return uni.risk[asset] <= ip.tol and not restricted


def replay(ledger, uni) -> float:
    """Rebuild every account from nav0 + external flows + fills; return max abs discrepancy vs live state."""
    C = len(ledger.cash)
    units = [[0.0] * uni.n for _ in range(C)]
    cash = [float(x) for x in ledger.nav0]
    for _d, c, amt in ledger.external:
        cash[c] += amt
    for (_d, c, _oid, a, q, p, fee, _m) in ledger.fills:
        units[c][a] += q
        cash[c] -= q * p + fee
    err = 0.0
    for c in range(C):
        err = max(err, abs(cash[c] - float(ledger.cash[c])))
        for a in range(uni.n):
            err = max(err, abs(units[c][a] - float(ledger.units[c][a])))
    return err


def _conv(o):
    if hasattr(o, "item"):
        return o.item()
    if isinstance(o, (set, tuple)):
        return list(o)
    return str(o)


class AuditLog:
    GENESIS = "0" * 64

    def __init__(self):
        self.entries = []
        self.head = self.GENESIS

    def append(self, day: int, kind: str, data: dict) -> None:
        body = json.dumps({"seq": len(self.entries), "day": day, "kind": kind, "data": data, "prev": self.head},
                          sort_keys=True, default=_conv)
        h = hashlib.sha256(body.encode()).hexdigest()
        self.entries.append((body, h))
        self.head = h

    @staticmethod
    def verify_entries(entries) -> bool:
        prev = AuditLog.GENESIS
        for body, h in entries:
            if json.loads(body)["prev"] != prev or hashlib.sha256(body.encode()).hexdigest() != h:
                return False
            prev = h
        return True

    def verify(self) -> bool:
        return self.verify_entries(self.entries)

    def write(self, path) -> None:
        with open(path, "w", encoding="utf-8") as f:
            for body, h in self.entries:
                f.write(json.dumps({"hash": h, "entry": json.loads(body)}) + "\n")
