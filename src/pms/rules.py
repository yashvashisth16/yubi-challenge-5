"""Vectorised compliance/suitability rule engine (used by the gate and the strategy's feasibility check).

The independent re-implementation used for verification lives in auditor.py (plain Python, no shared code).
"""
import numpy as np

EPS = 1e-9
RULES = ("NEG_CASH", "SHORT", "CASH_FLOOR", "SINGLE_CAP", "CLASS_MAX", "CLASS_MIN",
         "SUITABILITY", "RESTRICTED", "VOL")


def violations(uni, ip, w: np.ndarray, w_cash: float, cov: np.ndarray, vol_scale: float = 1.0) -> np.ndarray:
    """Magnitude (in NAV fractions / vol units) of each rule's violation for a portfolio of weights."""
    v = np.zeros(len(RULES))
    v[0] = max(0.0, -w_cash)
    v[1] = np.clip(-w, 0, None).sum()
    v[2] = max(0.0, ip.cash_floor - w_cash)
    v[3] = np.clip(w - ip.single_cap, 0, None)[uni.capped].sum()
    cw = np.bincount(uni.cls, weights=w, minlength=5)
    cw[0] += w_cash
    v[4] = np.clip(cw - ip.hi, 0, None).sum()
    v[5] = np.clip(ip.lo[1:] - cw[1:], 0, None).sum()
    v[6] = np.clip(w[uni.risk > ip.tol], 0, None).sum()
    v[7] = np.clip(w[ip.restricted_mask(uni)], 0, None).sum()
    var = float(w @ cov @ w)
    v[8] = max(0.0, np.sqrt(max(var, 0.0)) - ip.max_vol * vol_scale)
    return v


def breached(v: np.ndarray) -> list:
    return [RULES[i] for i in range(len(RULES)) if v[i] > EPS]
