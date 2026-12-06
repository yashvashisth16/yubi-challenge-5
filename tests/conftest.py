import dataclasses
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import numpy as np
import pytest

from pms.clients import IPS
from pms.config import SimConfig
from pms.gates import Basket, Executor, Gate, Order
from pms.ledger import Ledger
from pms.market import MarketData
from pms.universe import Universe


@pytest.fixture(scope="session")
def uni():
    return Universe()


def small_cfg(**kw):
    """Compressed 150-day horizon with every scheduled event inside it."""
    base = dict(horizon_days=150, crash_day=30, stress_len=20, rate_shock_day=60, drought_day=80,
                drought_len=10, restrict_day=45, downgrade_day=100, withdraw_day=120, n_clients=20)
    base.update(kw)
    return SimConfig(**base)


@pytest.fixture()
def rig(uni):
    """One moderate-risk client holding a balanced portfolio, plus gate/executor/ledger/ctx."""
    cfg = small_cfg()
    ip = IPS(0, 3, 0.30, False, {"TOBACCO"}, 0.30, 1e6)
    ip.set_tolerance(3)
    ledger = Ledger(np.array([1e6]), uni.n)
    mkt = MarketData(uni, cfg)
    ctx = mkt.ctx(0, uni.cov0)
    px = ctx.px
    for name, frac in (("GOV_SHORT", 0.30), ("GOV_LONG", 0.10), ("CORP_IG", 0.15), ("EQ_LARGE", 0.20),
                       ("EQ_HEALTH", 0.10), ("GOLD", 0.05)):
        a = uni.index[name]
        ledger.units[0][a] = frac * 1e6 / px[a]
    ledger.cash[0] = 1e6 - float(ledger.units[0] @ px)
    key = b"k" * 32
    return dict(cfg=cfg, ip=ip, ledger=ledger, ctx=ctx, gate=Gate(uni, cfg, key), ex=Executor(key, ledger), uni=uni)
