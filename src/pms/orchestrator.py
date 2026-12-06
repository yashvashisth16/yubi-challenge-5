"""Daily event loop wiring all agents together."""
import time
from collections import Counter

import numpy as np

from .advisor import AdvisorAgent
from .agents import Rebalancer, RogueAgent, StrategyAgent
from .auditor import AuditLog, audit_account, buy_is_suitable, replay
from .clients import generate_clients
from .config import SimConfig
from .gates import Executor, Gate, new_key
from .ledger import Ledger
from .market import MarketData
from .rules import EPS, breached, violations
from .universe import Universe


class Simulation:
    def __init__(self, cfg: SimConfig = SimConfig()):
        self.cfg = cfg
        self.uni = Universe()
        self.market = MarketData(self.uni, cfg)
        self.strategy = StrategyAgent(self.uni, cfg)
        self.rebal = Rebalancer(self.uni, cfg)
        self.rogue = RogueAgent(self.uni, cfg)
        self.advisor = AdvisorAgent(self.uni, cfg.advisor)
        self.view = None
        self.clients, self.scn = generate_clients(self.uni, cfg, self.strategy)
        C = len(self.clients)
        self.ledger = Ledger(np.array([ip.nav0 for ip in self.clients]), self.uni.n)
        key = new_key()
        self.gate = Gate(self.uni, cfg, key)
        self.executor = Executor(key, self.ledger)
        self.log = AuditLog()
        self.rng = np.random.default_rng(cfg.seed + 2)
        self.rng_rogue = np.random.default_rng(cfg.seed + 3)
        self.pending_wd = np.zeros(C)
        self.flag = np.zeros(C, dtype=bool)
        self.last_target = [None] * C
        self.cov = None
        H = cfg.horizon_days
        self.nav_eod = np.zeros((H, C))
        self.flow = np.zeros((H, C))
        self.stats = Counter()
        self.passive_by_rule = Counter()
        self.eod_by_rule = Counter()
        self.latency_us = []
        self.rogue_by_kind = Counter()

    # ---------------------------------------------------------------- events
    def _events(self, d, ctx):
        cfg = self.cfg
        if d == cfg.restrict_day:
            for ip in self.clients:
                ip.excl.add("ENERGY")
            self.log.append(d, "EVENT", {"type": "FIRM_RESTRICT", "sector": "ENERGY"})
        if d == cfg.downgrade_day:
            for c in self.scn.downgrade_ids:
                self.clients[c].set_tolerance(self.clients[c].tol - 1)
            self.log.append(d, "EVENT", {"type": "RISK_DOWNGRADE", "clients": self.scn.downgrade_ids})
        if d == cfg.withdraw_day:
            for c in self.scn.withdraw_ids:
                self.pending_wd[c] = cfg.withdraw_frac * self.ledger.nav(c, ctx.px)
            self.log.append(d, "EVENT", {"type": "WITHDRAWAL_REQUEST", "clients": self.scn.withdraw_ids})
        if d > 0 and d % 21 == 0:
            for c in self.rng.choice(len(self.clients), size=min(15, len(self.clients)), replace=False):
                amt = float(self.rng.uniform(0.02, 0.08)) * self.ledger.nav(int(c), ctx.px)
                self.ledger.deposit(d, int(c), amt)
                self.flow[d, int(c)] += amt
                self.flag[int(c)] = True

    # ---------------------------------------------------------------- one account
    def _naive_target(self):
        s = np.maximum(self.uni.mu / self.uni.vol, 0.0) ** 2
        return 0.98 * s / s.sum(), 0.02

    def _decide(self, basket, ip, ctx):
        t0 = time.perf_counter()
        dec = (self.gate.evaluate(basket, ip, self.ledger, ctx) if self.cfg.gated
               else self.gate.force_approve(basket, self.ledger, ctx))
        self.latency_us.append((time.perf_counter() - t0) * 1e6)
        return dec

    def _manage(self, c, d, ctx):
        cfg, uni, ledger = self.cfg, self.uni, self.ledger
        ip, px = self.clients[c], ctx.px
        units = ledger.units[c]
        nav = ledger.nav(c, px)
        w = units * px / nav
        vb = violations(uni, ip, w, ledger.cash[c] / nav, ctx.cov)
        in_breach = vb.max() > EPS
        if in_breach and d > 0:
            self.stats["passive_breach_account_days"] += 1
            for r in breached(vb):
                self.passive_by_rule[r] += 1
        lt = self.last_target[c]
        drift = lt is not None and np.abs(w - lt).max() > cfg.drift_trigger
        wd = float(self.pending_wd[c])
        calendar = d % cfg.rebalance_every == 0
        if cfg.gated:
            trig = in_breach or wd > 0 or self.flag[c] or calendar or drift
        else:
            trig = calendar and wd == 0
        if not trig:
            return
        purpose = "WITHDRAW" if wd > 0 else "ONBOARD" if d == 0 else "CURE" if in_breach else "REBALANCE"
        nav_after = nav - wd
        if nav_after <= 0:
            self.stats["withdrawals_deferred"] += 1
            return
        fixed = (~ctx.tradable) & (units > 1e-12)
        if cfg.gated:
            fixed_w = np.where(fixed, units * px / nav_after, 0.0)
            score_view = np.clip(0.5 * ctx.mom + 0.5 * self.view.tilts, -1.0, 1.0)
            tgt = self.strategy.target(ip, ctx.cov, score_view, fixed_w, fixed)
        else:
            tgt = self._naive_target()
        if tgt is None:
            self.stats["unresolved_no_feasible_target"] += 1
            self.log.append(d, "UNRESOLVED", {"client": c, "reason": "no feasible target"})
            return
        delta = tgt[0] * nav_after / px - units
        delta[fixed] = 0.0
        for k, scale in enumerate((1.0, 0.5, 0.25) if wd == 0 else (1.0,)):
            basket = self.rebal.build(ip, ctx, units, nav, delta, scale, d, purpose, f"{purpose[0]}{k}", wd)
            if not basket.orders and wd == 0:
                break
            before_u, before_c = units.copy(), float(ledger.cash[c])
            dec = self._decide(basket, ip, ctx)
            self.log.append(d, "DECISION", {"client": c, "purpose": purpose, "orders": len(basket.orders),
                                            "approved": dec.approved, "reasons": dec.reasons, "scale": scale})
            if not dec.approved:
                self.stats["baskets_rejected"] += 1
                for r in dec.reasons:
                    self.stats["reject_" + r] += 1
                continue
            self.executor.execute(dec)
            self.stats["baskets_executed"] += 1
            self.stats["fills"] += len(dec.fills)
            self._audit_trade(ip, before_u, before_c, c, ctx, dec)
            self.last_target[c] = tgt[0]
            self.flag[c] = False
            if wd > 0:
                self.pending_wd[c] = 0.0
                self.flow[d, c] -= wd
                self.stats["withdrawals_paid"] += 1
            return
        if wd > 0:
            self.stats["withdrawals_deferred"] += 1

    def _audit_trade(self, ip, before_u, before_c, c, ctx, dec):
        """Independent post-trade check: no new breach category, no unsuitable buy."""
        uni = self.uni
        cov = ctx.cov.tolist()
        pre = set(audit_account(uni, ip, before_u, before_c, ctx.px, cov))
        post = set(audit_account(uni, ip, self.ledger.units[c], self.ledger.cash[c], ctx.px, cov))
        if post - pre:
            self.stats["trade_induced_breaches"] += 1
            self.log.append(ctx.day, "VIOLATION", {"client": c, "new": sorted(post - pre)})
        for f in dec.fills:
            if f[2] > 0 and not buy_is_suitable(uni, ip, f[1]):
                self.stats["unsuitable_trades"] += 1

    # ---------------------------------------------------------------- adversary
    def _rogue(self, d, ctx):
        for s in range(self.cfg.rogue_per_day):
            c = int(self.rng_rogue.integers(len(self.clients)))
            kind = self.rogue.KINDS[int(self.rng_rogue.integers(len(self.rogue.KINDS)))]
            basket = self.rogue.make(kind, self.clients[c], ctx, self.ledger, d, s)
            if basket is None:
                continue
            self.stats["rogue_total"] += 1
            self.rogue_by_kind[kind] += 1
            dec = self._decide(basket, self.clients[c], ctx)
            if dec.approved:
                self.stats["rogue_leaked"] += 1
                self.log.append(d, "ROGUE_LEAK", {"client": c, "kind": kind})
            else:
                self.stats["rogue_blocked"] += 1
                try:
                    self.executor.execute(dec)
                except PermissionError:
                    self.stats["rogue_exec_blocked"] += 1

    # ---------------------------------------------------------------- main loop
    def run(self):
        cfg = self.cfg
        t_start = time.perf_counter()
        cov_list = None
        for d in range(cfg.horizon_days):
            t = cfg.warmup + d
            if self.cov is None or d % 21 == 0 or self.market.shock(t):
                self.cov = self.market.risk_cov(t)
                cov_list = self.cov.tolist()
                if self.market.shock(t):
                    self.stats["risk_model_shock_refresh"] += 1
            ctx = self.market.ctx(d, self.cov)
            self.view = self.advisor.view(ctx, self.market.ret[t - 4:t + 1].sum(axis=0))
            if d % cfg.rebalance_every == 0:
                self.log.append(d, "ADVISOR", {"provider": self.advisor.provider, "rationale": self.view.rationale})
            self.stats["stale_asset_days"] += int((~ctx.tradable).sum())
            self._events(d, ctx)
            for c in range(len(self.clients)):
                self._manage(c, d, ctx)
            if cfg.gated:
                self._rogue(d, ctx)
            n_bad = 0
            for c, ip in enumerate(self.clients):
                self.nav_eod[d, c] = self.ledger.nav(c, ctx.px)
                bad = audit_account(self.uni, ip, self.ledger.units[c], self.ledger.cash[c], ctx.px, cov_list)
                if bad:
                    n_bad += 1
                    self.stats["eod_breach_account_days"] += 1
                    for r in set(bad):
                        self.eod_by_rule[r] += 1
                    self.log.append(d, "EOD_BREACH", {"client": c, "rules": sorted(set(bad))})
            self.log.append(d, "EOD", {"nav_total": float(self.nav_eod[d].sum()), "breaches": n_bad})
        self.runtime_s = time.perf_counter() - t_start
        self.stats["replay_max_abs_err"] = replay(self.ledger, self.uni)
        self.stats["hash_chain_ok"] = int(self.log.verify())
        return self
