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
- **Market**: multivariate Student-t (ν=5, 3 factors), 2x vol window, crash (−5/−6/−4%), rate shock, ADV cut 10x with 4x spreads, 0.2% stale feeds (frozen, not traded). Risk model blends 126-day covariance with a prior, refreshed monthly and on shocks.
- **Verification**: `auditor.py` re-implements every rule in plain Python (no shared code); property tests require agreement. Ledger replay, signed approvals, SHA-256 chain.
- Numpy only: 50x14 per-account vector checks are cheap.

## 5. Invariants, Concurrency & Edge Conditions
Asserted in tests and printed every run: 0 end-of-day breach account-days; 0 trade-induced breaches; 0 unsuitable trades; 0 rogue baskets approved; ledger replay error <1e-6; no double fills; intact hash chain; same seed gives identical audit head.
Edge tests: restricted/unsuitable buys, shorts, overspend, concentration, cash drain, NaN/inf/negative qty, liquidity, stale price, duplicate ids, forged/tampered signatures, one bad order rejects the basket, breached accounts may only reduce breach, cures exempt from turnover cap, 5% stale feeds with long drought, 5 seeds, hypothesis fuzzing.
Concurrency: single-threaded for determinism; accounts are independent so production would shard by client (§7).

## 6. Empirical Benchmarks
Environment: Windows, Python 3.13.5, numpy 2.4.1, seed 7, 50 clients, 504 days, one thread, synthetic data (not market performance claims).

| Metric | Gated | Ungated baseline |
|---|---|---|
| EOD breach account-days | **0** of 25,200 | 25,200 |
| Unsuitable trades | **0** (7,846 fills) | 3,019 |
| Trade-induced breaches | **0** | 278 |
| Rogue baskets approved | **0** of 1,341 | n/a |
| Passive breaches cured same day | 12 | n/a |
| Runtime (2 years) | ~6.3 s | ~6 s |
| Gate latency p50/p95/p99 | 259/435/550 µs | |
| Return / vol / median Sharpe | 2.96% / 5.9% / −0.13 | |
| Cost; turnover | 2.6 bps/yr; 0.87x/yr | |

Sharpe is low because most clients are conservative against a 3% risk-free rate in a synthetic market. The system optimises compliance, not alpha.

## 7. Trade-Off Analysis & Scalability Limits
- Componentwise non-worsening is conservative and may block a mixed trade a human would accept.
- Buffers cost return but prevent intraday breaches. Only 12 passive breaches occurred, so the scenarios are mild; a gap larger than the buffer would breach before the same-day cure.
- At 10x scale the bottlenecks are the per-account Python loop and the O(n²) auditor variance. Remedy: batch accounts into matrix ops, cache Σw, shard by client behind a queue with per-account ordering, run the auditor as a separate async process. ADV is checked per order, not across clients; at scale it needs a shared liquidity budget.
- The Docker image is untested locally (Docker not installed on the dev machine).

## 8. AI Assistance Audit Log
Tool: Claude via Antigravity (design, code, tests). Flaws caught by tests:
1. The approval signature covered fills but not orders, so a tampered basket reused a valid token. The forged-signature test caught it; the signature now binds orders.
2. The first turnover test failed on compliance before reaching the turnover rule; rewritten with a compliant swap.
3. A property test fed an all-zero portfolio (NAV=0) and showed a false auditor/engine mismatch; fixed with `assume`.
