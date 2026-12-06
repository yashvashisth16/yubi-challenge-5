# Problem 5 – Autonomous Portfolio Management System

**Candidate Name:** [Full Name]
**Institution & Roll Identifier:** [College Name | Roll Number]
**GitHub Repository Link:** [URL]
**Target Commit Hash:** [SHA]

## 1. Problem Definition
Manage 50 accounts for two simulated years under each client's Investment Policy Statement (IPS) with zero breaches and zero unsuitable trades. Breaches also arise without trades (drift, restriction changes, downgrades, deposits), and agents may propose illegal trades. "Zero breach" here means: (a) no executed trade creates or worsens a breach; (b) every account is compliant at every end of day (passive breaches are cured same day).

## 2. Solution Approach
1. Each day the market moves and scheduled events fire: ENERGY restriction, 5 risk downgrades, 4 withdrawals (20% NAV), monthly deposits, crash, rate shock, liquidity drought, stale prices.
2. A trigger (breach, 21-day calendar, drift >7%, withdrawal, deposit) makes the Strategy agent build a target.
3. The Rebalancer turns it into liquidity-clamped orders; the gate approves or rejects the whole basket atomically.
4. Rejected baskets retry at 50%/25% size. Execution requires the gate's HMAC signature.
5. An independent auditor re-checks every account daily; all events go to a hash-chained log.

Trade-offs: deterministic code decides safety and agents only propose (less "autonomous" than an LLM in the loop, but provable). Basket-level gating avoids deadlocks such as a sell that raises cash above a cash cap. Targets sit 10% inside limits so normal drift does not breach.

## 3. User Interface
CLI `python -m pms`: JSON summary, PASS/FAIL, `reports/summary.json`, `reports/audit_log.jsonl`.

## 4. System Architecture & Technical Approach
- **Rules** (NAV-normalised weights): cash ≥ floor, no shorts, single-name cap (non-sovereign), class min/max, risk level ≤ tolerance, no restricted sector/ESG, ex-ante vol √(wᵀΣw) ≤ limit. Output: violation vector v ∈ R⁹.
- **Gate**: per-order checks (finite positive qty, tradable price, ≤5% ADV, suitable buy, no short, no duplicate id) plus state check on the hypothetical post-trade portfolio: `v_after = 0` or `v_after ≤ v_before` componentwise. Costs use the same function as execution, so approved fills are exactly what is booked.
- **Strategy**: class allocation, per-class water-filling under caps, then a convex blend toward a low-vol safe portfolio. All constraints are convex, so the blend of two feasible points stays feasible. IPS generation rejects clients infeasible even after the future restriction/downgrade.
- **Market**: Student-t (?=5, 3 factors), 2x-vol window, crash, rate shock, ADV cut 10x, 0.2% stale feeds (frozen, not traded). Risk model: 126-day covariance blended with a prior, refreshed monthly/on shocks.
- **LLM seat**: `AdvisorAgent` proposes per-asset tilts and a rationale; output is sanitised (finite, clipped, shape-checked) and only feeds strategy scores, never orders or limits. Default `stub` is deterministic/offline; `openai` is optional with fallback. A malicious advisor is a tested adversary.`n- **Verification**: `auditor.py` re-implements every rule in plain Python (no shared code); property tests require agreement. Ledger replay, signed approvals, SHA-256 chain.

## 5. Invariants, Concurrency & Edge Conditions
Asserted in tests and printed every run: 0 end-of-day breach account-days; 0 trade-induced breaches; 0 unsuitable trades; 0 rogue baskets approved; ledger replay error <1e-6; no double fills; intact hash chain; same seed gives identical audit head.
Edge tests: restricted/unsuitable buys, shorts, overspend, concentration, cash drain, NaN/negative qty, liquidity, stale price, duplicate ids, forged signatures, atomic basket rejection, 5 seeds, stale/drought stress, hypothesis fuzzing.
Concurrency: single-threaded for determinism; accounts are independent so production would shard by client (§7).

## 6. Empirical Benchmarks
Environment: Windows, Python 3.11.18, numpy 2.4.1, seed 7, 504 days, one thread, synthetic data.

| Metric | Gated | Ungated baseline |
|---|---|---|
| EOD breach account-days | **0** of 25,200 | 25,200 |
| Unsuitable trades | **0** (7,877 fills) | 3,019 |
| Trade-induced breaches | **0** | 278 |
| Rogue baskets approved | **0** of 1,341 | n/a |
| Passive breaches cured same day | 12 | n/a |
| Runtime (2 years) | ~6.3 s | ~6 s |
| Gate latency p50/p95/p99 | 259/435/550 µs | |
| Return / vol / median Sharpe | 2.96% / 5.9% / −0.13 | |
| Cost; turnover | 2.4 bps/yr; 0.82x/yr | |

Sharpe is low: conservative clients, synthetic market, 3% risk-free. The system optimises compliance, not alpha.

## 7. Trade-Off Analysis & Scalability Limits
- Componentwise non-worsening is conservative; buffers cost return. Only 12 passive breaches occurred (mild scenarios); a gap beyond the buffer would breach before the same-day cure.
- At 10x: bottlenecks are the per-account Python loop and O(n�) auditor variance. Remedy: batch accounts into matrix ops, shard by client behind a queue, run the auditor asynchronously; add a cross-client ADV budget.
- Docker image untested locally (Docker not installed).

## 8. AI Assistance Audit Log
Tool: Claude via Antigravity. Flaws caught by tests:
1. The approval signature covered fills but not orders, so a tampered basket reused a valid token. The forged-signature test caught it; the signature now binds orders.
2. A turnover test failed on compliance first; rewritten.
3. A property test fed an all-zero portfolio (NAV=0) and showed a false auditor/engine mismatch; fixed with `assume`.
