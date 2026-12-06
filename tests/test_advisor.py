"""The LLM seat is untrusted: garbage/hostile advisor output must never break an invariant."""
import numpy as np

from conftest import small_cfg
from pms.advisor import AdvisorAgent, MAX_RATIONALE, sanitize
from pms.orchestrator import Simulation
from pms.report import summarize, verdict


def test_sanitize_neutralises_garbage():
    n = 14
    assert np.all(sanitize([float("nan")] * n, "x", n).tilts == 0)
    assert sanitize([1e9] * n, "x", n).tilts.max() == 1.0
    assert np.all(sanitize([1.0] * (n + 3), "x", n).tilts == 0)       # wrong shape
    assert np.all(sanitize(["a"] * n, "x", n).tilts == 0)             # not numeric
    v = sanitize([0.0] * n, "A" * 5000 + "\x00\x1b", n)
    assert len(v.rationale) <= MAX_RATIONALE and v.rationale.isprintable()


def test_unknown_provider_and_missing_key_fall_back_to_stub(monkeypatch):
    from pms.universe import Universe
    assert AdvisorAgent(Universe(), "does-not-exist").provider == "stub"
    monkeypatch.setenv("PMS_LLM_BASE_URL", "http://127.0.0.1:9")      # unreachable -> must fall back, not crash
    a = AdvisorAgent(Universe(), "openai")
    from pms.market import MarketData
    m = MarketData(Universe(), small_cfg())
    ctx = m.ctx(0, Universe().cov0)
    v = a.view(ctx, m.ret[:5].sum(axis=0))
    assert v.tilts.shape == (14,) and np.isfinite(v.tilts).all()


def test_malicious_advisor_cannot_cause_breach():
    s = summarize(Simulation(small_cfg(advisor="malicious")).run())
    assert verdict(s), s["invariants"]
    assert s["advisor"] == "malicious"


def test_stub_advisor_is_deterministic():
    a = Simulation(small_cfg(seed=9)).run()
    b = Simulation(small_cfg(seed=9)).run()
    assert a.log.head == b.log.head


def test_env_var_selects_advisor_provider(monkeypatch):
    monkeypatch.setenv("PMS_LLM_PROVIDER", "malicious")
    sim = Simulation(small_cfg(n_clients=5, horizon_days=30)).run()
    assert sim.advisor.provider == "malicious"
    assert verdict(summarize(sim))
