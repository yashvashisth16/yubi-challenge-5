"""Client Investment Policy Statements (IPS) and deterministic generation of 50 feasible accounts."""
import copy
from dataclasses import dataclass, field

import numpy as np

from .config import SimConfig
from .universe import Universe

# risk tolerance -> ((lo, hi) per class in order CASH, GOV, CORP, EQ, ALT ; max annual vol)
TEMPLATES = {
    1: (((0.05, 1.0), (0.0, 1.0), (0.0, 0.0), (0.0, 0.0), (0.0, 0.0)), 0.05),
    2: (((0.03, 0.5), (0.2, 0.9), (0.0, 0.4), (0.0, 0.25), (0.0, 0.0)), 0.08),
    3: (((0.02, 0.3), (0.1, 0.6), (0.0, 0.4), (0.2, 0.6), (0.0, 0.15)), 0.12),
    4: (((0.02, 0.25), (0.0, 0.4), (0.0, 0.3), (0.4, 0.8), (0.0, 0.2)), 0.17),
    5: (((0.01, 0.2), (0.0, 0.3), (0.0, 0.2), (0.5, 0.9), (0.0, 0.3)), 0.25),
}


@dataclass
class IPS:
    cid: int
    tol: int
    single_cap: float
    esg_only: bool
    excl: set
    turnover_cap: float
    nav0: float
    lo: np.ndarray = field(default=None, repr=False)
    hi: np.ndarray = field(default=None, repr=False)
    max_vol: float = 0.0

    def set_tolerance(self, tol: int) -> None:
        self.tol = tol
        bands, vol = TEMPLATES[tol]
        self.lo = np.array([b[0] for b in bands])
        self.hi = np.array([b[1] for b in bands])
        self.max_vol = vol

    @property
    def cash_floor(self) -> float:
        return float(self.lo[0])

    def restricted_mask(self, uni: Universe) -> np.ndarray:
        m = np.array([s in self.excl for s in uni.sector], dtype=bool)
        if self.esg_only:
            m |= ~uni.esg
        return m

    def eligible_mask(self, uni: Universe) -> np.ndarray:
        """Assets that may be BOUGHT: suitable for the risk tolerance and not restricted."""
        return (uni.risk <= self.tol) & ~self.restricted_mask(uni)


@dataclass
class Scenario:
    downgrade_ids: list
    withdraw_ids: list


def generate_clients(uni: Universe, cfg: SimConfig, strategy):
    rng = np.random.default_rng(cfg.seed + 1)
    tols = rng.choice([1, 2, 3, 4, 5], size=cfg.n_clients, p=[0.10, 0.20, 0.30, 0.25, 0.15])
    cov0, zero_m = uni.cov0, np.zeros(uni.n)
    nomask = np.zeros(uni.n, dtype=bool)

    def feasible(ip):
        v = copy.deepcopy(ip)
        if strategy.target(v, cov0, zero_m, zero_m, nomask) is None:
            return False
        v.excl.add("ENERGY")                                  # mid-horizon firm restriction
        return strategy.target(v, cov0, zero_m, zero_m, nomask) is not None

    clients = []
    for cid in range(cfg.n_clients):
        for _ in range(100):
            tol = int(tols[cid])
            ip = IPS(cid, tol, float(rng.uniform(0.20, 0.35)), bool(rng.random() < 0.3), set(),
                     float(rng.uniform(0.15, 0.35)),
                     float(np.exp(rng.uniform(np.log(3e5), np.log(3e6)))))
            ip.set_tolerance(tol)
            if rng.random() < 0.4:
                ip.excl.add(str(rng.choice(["TECH", "ENERGY", "TOBACCO", "EM"])))
            if feasible(ip):
                break
        else:
            raise RuntimeError(f"could not build a feasible IPS for client {cid}")
        clients.append(ip)

    # scenario clients: downgrades must remain feasible after the downgrade AND the energy restriction
    order = rng.permutation(cfg.n_clients)
    down = []
    for cid in order:
        ip = clients[int(cid)]
        if ip.tol < 3 or len(down) >= cfg.n_downgrades:
            continue
        v = copy.deepcopy(ip)
        v.excl.add("ENERGY")
        v.set_tolerance(ip.tol - 1)
        if strategy.target(v, cov0, zero_m, zero_m, nomask) is not None:
            down.append(int(cid))
    wd = [int(c) for c in order[: cfg.n_withdrawals]]
    return clients, Scenario(down, wd)
