"""Metrics, reporting and CLI summary."""
import json
import math

import numpy as np


def client_returns(sim) -> np.ndarray:
    nav, flow = sim.nav_eod, sim.flow
    prev = np.vstack([sim.ledger.nav0[None, :], nav[:-1]])
    return (nav - flow) / prev - 1.0


def summarize(sim) -> dict:
    r = client_returns(sim)
    H, C = r.shape
    yrs = H / 252
    cum = np.cumprod(1 + r, axis=0)
    ann_ret = cum[-1] ** (1 / yrs) - 1
    ann_vol = r.std(axis=0, ddof=1) * math.sqrt(252)
    sharpe = (r.mean(axis=0) - 0.03 / 252) / np.maximum(r.std(axis=0, ddof=1), 1e-12) * math.sqrt(252)
    mdd = (1 - cum / np.maximum.accumulate(cum, axis=0)).max(axis=0)
    fills = sim.ledger.fills
    notional = sum(abs(f[4]) * f[7] for f in fills)
    cost = sum(abs(f[4]) * abs(f[5] - f[7]) + f[6] for f in fills)
    avg_nav = float(sim.nav_eod.mean(axis=0).sum())
    lat = np.array(sim.latency_us) if sim.latency_us else np.zeros(1)
    s = sim.stats
    return {
        "mode": "gated" if sim.cfg.gated else "NAIVE_BASELINE_NO_GATE",
        "seed": sim.cfg.seed, "advisor": sim.advisor.provider, "clients": C, "days": H,
        "runtime_s": round(sim.runtime_s, 2),
        "invariants": {
            "eod_breach_account_days": s["eod_breach_account_days"],
            "trade_induced_breaches": s["trade_induced_breaches"],
            "unsuitable_trades": s["unsuitable_trades"],
            "rogue_total": s["rogue_total"], "rogue_leaked": s["rogue_leaked"],
            "rogue_exec_blocked": s["rogue_exec_blocked"],
            "unresolved_no_feasible_target": s["unresolved_no_feasible_target"],
            "ledger_replay_max_abs_err": s["replay_max_abs_err"],
            "audit_hash_chain_ok": bool(s["hash_chain_ok"]),
        },
        "activity": {
            "passive_breach_account_days_cured": s["passive_breach_account_days"],
            "passive_by_rule": dict(sim.passive_by_rule),
            "eod_by_rule": dict(sim.eod_by_rule),
            "baskets_executed": s["baskets_executed"], "baskets_rejected": s["baskets_rejected"],
            "fills": s["fills"], "withdrawals_paid": s["withdrawals_paid"],
            "withdrawals_deferred": s["withdrawals_deferred"],
            "stale_asset_days": s["stale_asset_days"],
            "risk_model_shock_refreshes": s["risk_model_shock_refresh"],
            "rogue_by_kind": dict(sim.rogue_by_kind),
        },
        "performance": {
            "mean_ann_return": round(float(ann_ret.mean()), 4),
            "median_sharpe": round(float(np.median(sharpe)), 3),
            "mean_ann_vol": round(float(ann_vol.mean()), 4),
            "mean_max_drawdown": round(float(mdd.mean()), 4),
            "worst_max_drawdown": round(float(mdd.max()), 4),
            "annual_turnover": round(notional / avg_nav / yrs, 3),
            "cost_bps_of_nav_per_year": round(cost / avg_nav / yrs * 1e4, 2),
        },
        "gate_latency_us": {q: round(float(np.percentile(lat, p)), 1)
                            for q, p in (("p50", 50), ("p95", 95), ("p99", 99), ("max", 100))},
        "audit_head": sim.log.head,
    }


def verdict(summary: dict) -> bool:
    i = summary["invariants"]
    return (i["eod_breach_account_days"] == 0 and i["trade_induced_breaches"] == 0
            and i["unsuitable_trades"] == 0 and i["rogue_leaked"] == 0
            and i["unresolved_no_feasible_target"] == 0 and i["audit_hash_chain_ok"]
            and i["ledger_replay_max_abs_err"] < 1e-6)


def write(summary_list, sim, out_dir) -> None:
    import os
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "summary.json"), "w") as f:
        json.dump(summary_list, f, indent=2)
    sim.log.write(os.path.join(out_dir, "audit_log.jsonl"))
