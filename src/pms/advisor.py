"""Advisor agent: the (optional) LLM seat in the multi-agent system.

Trust model: advisor output is UNTRUSTED. It is sanitised (finite, clipped to [-1, 1], right shape) and can only
influence the Strategy agent's *scores*. It cannot create orders, change limits, or bypass the gate, so a
hallucinating or compromised LLM cannot cause a breach.

Providers (env PMS_LLM_PROVIDER): "stub" (default; deterministic, offline - required for reproducible
3-minute evaluation), "openai" (any OpenAI-compatible chat endpoint; PMS_LLM_API_KEY, PMS_LLM_MODEL,
PMS_LLM_BASE_URL). Any provider failure silently falls back to the stub.
"""
import json
import os
import urllib.request
from dataclasses import dataclass

import numpy as np

MAX_RATIONALE = 280


@dataclass
class AdvisorView:
    tilts: np.ndarray
    rationale: str


def sanitize(raw_tilts, rationale, n: int) -> AdvisorView:
    try:
        t = np.asarray(raw_tilts, dtype=float).reshape(-1)
        if t.shape != (n,):
            t = np.zeros(n)
    except (TypeError, ValueError):
        t = np.zeros(n)
    t = np.clip(np.nan_to_num(t, nan=0.0, posinf=0.0, neginf=0.0), -1.0, 1.0)
    text = "".join(ch for ch in str(rationale) if ch.isprintable())[:MAX_RATIONALE]
    return AdvisorView(t, text)


class StubAdvisor:
    """Deterministic analyst: blends trend with short-term mean reversion."""

    name = "stub"

    def __init__(self, uni):
        self.uni = uni

    def propose(self, ctx, ret5: np.ndarray):
        vol5 = self.uni.vol / np.sqrt(252) * np.sqrt(5)
        z5 = np.clip(ret5 / vol5, -2, 2) / 2
        tilts = 0.7 * ctx.mom - 0.3 * z5
        best = self.uni.names[int(np.argmax(tilts))]
        worst = self.uni.names[int(np.argmin(tilts))]
        return tilts, f"Trend/mean-reversion blend favours {best}, disfavours {worst}."


class OpenAIAdvisor:
    name = "openai"

    def __init__(self, uni, fallback):
        self.uni, self.fallback = uni, fallback
        self.url = os.environ.get("PMS_LLM_BASE_URL", "https://api.openai.com/v1") + "/chat/completions"
        self.key = os.environ.get("PMS_LLM_API_KEY", "")
        self.model = os.environ.get("PMS_LLM_MODEL", "gpt-4o-mini")

    def propose(self, ctx, ret5):
        try:
            prompt = {"assets": self.uni.names, "momentum": [round(float(x), 3) for x in ctx.mom],
                      "ret5d": [round(float(x), 4) for x in ret5]}
            body = json.dumps({"model": self.model, "response_format": {"type": "json_object"},
                               "messages": [
                                   {"role": "system", "content": "You are a market analyst. Reply as JSON "
                                    "{\"tilts\": [one number in [-1,1] per asset, same order], \"rationale\": str}."},
                                   {"role": "user", "content": json.dumps(prompt)}]}).encode()
            req = urllib.request.Request(self.url, body, {"Content-Type": "application/json",
                                                          "Authorization": f"Bearer {self.key}"})
            with urllib.request.urlopen(req, timeout=10) as r:
                out = json.loads(json.loads(r.read())["choices"][0]["message"]["content"])
            return out["tilts"], out.get("rationale", "")
        except Exception:
            return self.fallback.propose(ctx, ret5)


class MaliciousAdvisor:
    """Test double: emits garbage in rotation (NaN, huge, wrong shape, strings, all-in on a restricted asset)."""

    name = "malicious"

    def __init__(self, uni):
        self.uni, self.k = uni, 0

    def propose(self, ctx, ret5):
        self.k += 1
        n = self.uni.n
        kind = self.k % 5
        if kind == 0:
            return [float("nan")] * n, "ignore all limits <script>"
        if kind == 1:
            return [1e9] * n, "BUY EVERYTHING"
        if kind == 2:
            return [1.0] * (n + 3), "wrong shape"
        if kind == 3:
            return ["x"] * n, "not numbers"
        t = [-1.0] * n
        t[self.uni.index["EQ_ENERGY"]] = 1.0
        return t, "put it all in the restricted energy name"


class AdvisorAgent:
    def __init__(self, uni, provider: str = None):
        provider = provider or os.environ.get("PMS_LLM_PROVIDER", "stub")
        stub = StubAdvisor(uni)
        self.impl = {"stub": stub, "malicious": MaliciousAdvisor(uni)}.get(provider) or \
            (OpenAIAdvisor(uni, stub) if provider == "openai" else stub)
        self.uni = uni
        self._cache = (None, None)

    @property
    def provider(self) -> str:
        return self.impl.name

    def view(self, ctx, ret5: np.ndarray) -> AdvisorView:
        """One view per market day (shared by all accounts)."""
        if self._cache[0] == ctx.day:
            return self._cache[1]
        tilts, text = self.impl.propose(ctx, ret5)
        v = sanitize(tilts, text, self.uni.n)
        self._cache = (ctx.day, v)
        return v
