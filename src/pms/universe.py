"""Investable universe: 14 instruments across 5 asset classes plus cash."""
import numpy as np

CLASSES = ("CASH", "GOV", "CORP", "EQ", "ALT")
GOV_IDX = 1

# name, class, risk(1-5), sector, esg_ok, exp.return, vol, spread_bps, ADV($), factor loadings (equity, rates, commodity)
_SPEC = [
    ("GOV_SHORT", "GOV", 1, "SOV", True, 0.030, 0.010, 1, 3e9, (0.00, 0.50, 0.00)),
    ("GOV_LONG", "GOV", 2, "SOV", True, 0.040, 0.070, 2, 2e9, (-0.10, 0.90, 0.00)),
    ("CORP_IG", "CORP", 2, "CREDIT", True, 0.050, 0.060, 5, 1e9, (0.30, 0.60, 0.00)),
    ("CORP_HY", "CORP", 4, "CREDIT", True, 0.070, 0.100, 15, 5e8, (0.60, 0.20, 0.00)),
    ("EQ_LARGE", "EQ", 3, "BROAD", True, 0.090, 0.160, 2, 3e9, (0.95, 0.00, 0.00)),
    ("EQ_TECH", "EQ", 4, "TECH", True, 0.110, 0.240, 3, 2e9, (0.85, -0.05, 0.00)),
    ("EQ_ENERGY", "EQ", 4, "ENERGY", False, 0.080, 0.270, 5, 8e8, (0.60, 0.00, 0.50)),
    ("EQ_UTIL", "EQ", 3, "UTIL", True, 0.070, 0.130, 4, 6e8, (0.50, 0.40, 0.00)),
    ("EQ_HEALTH", "EQ", 3, "HEALTH", True, 0.080, 0.150, 4, 7e8, (0.70, 0.10, 0.00)),
    ("EQ_EM", "EQ", 4, "EM", True, 0.090, 0.220, 8, 6e8, (0.80, 0.00, 0.10)),
    ("EQ_SMALL", "EQ", 5, "SMALL", True, 0.100, 0.300, 10, 5e8, (0.85, 0.00, 0.00)),
    ("EQ_TOBACCO", "EQ", 3, "TOBACCO", False, 0.070, 0.170, 6, 5e8, (0.50, 0.10, 0.00)),
    ("GOLD", "ALT", 3, "GOLD", True, 0.040, 0.150, 4, 1.5e9, (0.05, 0.20, 0.50)),
    ("COMMOD", "ALT", 5, "COMMOD", True, 0.050, 0.250, 12, 6e8, (0.20, 0.00, 0.80)),
]


class Universe:
    def __init__(self):
        s = _SPEC
        self.n = len(s)
        self.names = [x[0] for x in s]
        self.index = {nm: i for i, nm in enumerate(self.names)}
        self.cls = np.array([CLASSES.index(x[1]) for x in s])
        self.risk = np.array([x[2] for x in s])
        self.sector = [x[3] for x in s]
        self.esg = np.array([x[4] for x in s], dtype=bool)
        self.mu = np.array([x[5] for x in s])
        self.vol = np.array([x[6] for x in s])
        self.spread_bps = np.array([x[7] for x in s], dtype=float)
        self.adv = np.array([x[8] for x in s])
        self.loadings = np.array([x[9] for x in s])
        idio = 1.0 - (self.loadings ** 2).sum(axis=1)
        assert (idio > 0).all(), "factor loadings must leave positive idiosyncratic variance"
        self.corr = self.loadings @ self.loadings.T + np.diag(idio)
        self.cov0 = np.outer(self.vol, self.vol) * self.corr   # annualised
        self.chol = np.linalg.cholesky(self.corr)
        self.capped = self.cls != GOV_IDX   # single-name cap applies to non-sovereign instruments
