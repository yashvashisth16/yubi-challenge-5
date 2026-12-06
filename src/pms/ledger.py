"""Account ledger: the single source of truth for holdings and cash. Mutations are atomic and idempotent."""
import numpy as np


class LedgerError(Exception):
    pass


class DoubleFill(LedgerError):
    pass


class Ledger:
    def __init__(self, nav0: np.ndarray, n_assets: int):
        self.nav0 = nav0.copy()
        self.units = np.zeros((len(nav0), n_assets))
        self.cash = nav0.astype(float).copy()
        self.fills = []        # (day, client, order_id, asset, signed_qty, exec_px, fee, mid_px)
        self.external = []     # (day, client, signed_amount)  deposits(+)/withdrawals(-)
        self.executed = set()

    def nav(self, c: int, px: np.ndarray) -> float:
        return float(self.cash[c] + self.units[c] @ px)

    def deposit(self, day: int, c: int, amount: float) -> None:
        if not np.isfinite(amount) or amount <= 0:
            raise LedgerError("invalid deposit")
        self.cash[c] += amount
        self.external.append((day, c, float(amount)))

    def apply(self, day: int, c: int, fills, cash_out: float) -> None:
        """fills: iterable of (order_id, asset, signed_qty, exec_px, fee, mid_px). All-or-nothing."""
        ids = [f[0] for f in fills]
        if len(set(ids)) != len(ids) or any(i in self.executed for i in ids):
            raise DoubleFill("order id already executed")
        units = self.units[c].copy()
        cash = float(self.cash[c]) - cash_out
        for _, a, q, p, fee, _m in fills:
            units[a] += q
            cash -= q * p + fee
        if units.min() < -1e-9:
            raise LedgerError("short position")
        if cash < -1e-6:
            raise LedgerError("negative cash")
        self.units[c] = np.maximum(units, 0.0)    # clamps only float dust (> -1e-9)
        self.cash[c] = max(cash, 0.0)             # clamps only float dust (> -1e-6)
        self.executed.update(ids)
        for f in fills:
            self.fills.append((day, c, f[0], f[1], f[2], f[3], f[4], f[5]))
        if cash_out:
            self.external.append((day, c, -float(cash_out)))
