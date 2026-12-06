"""Seeded synthetic market: fat-tailed correlated returns, crash/rate-shock/liquidity-drought/stale-price scenarios."""
import math
from dataclasses import dataclass

import numpy as np

from .config import SimConfig
from .universe import Universe


@dataclass
class MarketCtx:
    day: int
    px: np.ndarray          # valuation prices (last valid observation, forward-filled)
    tradable: np.ndarray    # False where the price feed is stale/NaN today
    adv: np.ndarray
    spread_bps: np.ndarray
    dvol: np.ndarray        # daily vol estimate used by the impact model
    cov: np.ndarray         # annualised risk-model covariance (shared by gate and auditor)
    mom: np.ndarray         # momentum z in [-1, 1]
    cfg: SimConfig

    def exec_price(self, i: int, side: int, notional: float) -> float:
        impact = self.cfg.impact_k * self.dvol[i] * math.sqrt(max(notional, 0.0) / self.adv[i])
        return float(self.px[i] * (1.0 + side * (self.spread_bps[i] / 2e4 + impact)))


class MarketData:
    def __init__(self, uni: Universe, cfg: SimConfig):
        self.uni, self.cfg = uni, cfg
        rng = np.random.default_rng(cfg.seed)
        W, H, n = cfg.warmup, cfg.horizon_days, uni.n
        T = W + H
        nu = 5.0
        z = rng.standard_normal((T, n))
        chi = rng.chisquare(nu, (T, 1))
        tdraw = z * np.sqrt((nu - 2.0) / chi)             # multivariate Student-t (shared chi per day)
        corr_z = tdraw @ uni.chol.T

        self.volmult = np.ones(T)
        a = W + cfg.crash_day
        self.volmult[a:a + cfg.stress_len] = 2.0
        r = uni.mu / 252 + corr_z * uni.vol / math.sqrt(252) * self.volmult[:, None]
        for k, s in enumerate((-0.05, -0.06, -0.04)):    # equity crash
            if a + k < T:
                r[a + k] += s * uni.loadings[:, 0]
        b = W + cfg.rate_shock_day                       # rates shock
        if b < T:
            r[b] += -0.04 * uni.loadings[:, 1]
        r = np.clip(r, -0.5, 0.5)
        self.ret = r
        self.true_px = 100.0 * np.cumprod(1.0 + r, axis=0)

        self.stale = rng.random((T, n)) < cfg.p_stale
        self.stale[: W + 1] = False
        self.px_val = self.true_px.copy()
        for t in range(1, T):
            m = self.stale[t]
            self.px_val[t, m] = self.px_val[t - 1, m]

        self.adv = np.tile(uni.adv, (T, 1))
        self.spread = np.tile(uni.spread_bps, (T, 1))
        d0 = W + cfg.drought_day
        self.adv[d0:d0 + cfg.drought_len] *= 0.1
        self.spread[d0:d0 + cfg.drought_len] *= 4.0
        self.dvol = uni.vol[None, :] / math.sqrt(252) * self.volmult[:, None]

    def shock(self, t: int) -> bool:
        return bool(np.max(np.abs(self.ret[t]) / (self.uni.vol / math.sqrt(252))) > 4.0)

    def risk_cov(self, t: int) -> np.ndarray:
        W = self.cfg.warmup
        sample = np.cov(self.ret[max(t - W, 1):t + 1].T) * 252
        return 0.5 * sample + 0.5 * self.uni.cov0

    def momentum(self, t: int) -> np.ndarray:
        win = self.ret[t - 62:t + 1]
        tstat = win.mean(axis=0) / (self.uni.vol / math.sqrt(252)) * math.sqrt(63)
        return np.clip(tstat / 2.0, -1.0, 1.0)

    def ctx(self, day: int, cov: np.ndarray) -> MarketCtx:
        t = self.cfg.warmup + day
        return MarketCtx(day, self.px_val[t], ~self.stale[t], self.adv[t], self.spread[t],
                         self.dvol[t], cov, self.momentum(t), self.cfg)
