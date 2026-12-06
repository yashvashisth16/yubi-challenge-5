**Submission Header:** Problem 5 - Autonomous Portfolio Management System
**Candidate Name:** Yash Vashisth
**Institution & Roll Identifier:** VIT Bhopal University | 23BAI10717
**GitHub Repository Link:** https://github.com/yashvashisth16/yubi-challenge-5
**Target Commit Hash:** Frozen HEAD SHA (provided in submission form)

## 1. Problem Definition
Manage 50 client accounts over two simulated years (504 days) under individual Investment Policy Statements (IPS) with zero compliance breaches and zero unsuitable trades. Breaches also occur passively (drift, restriction updates, downgrades), and agents may emit illegal orders. "Zero breach" means: (a) no trade creates or worsens a breach; (b) every account is compliant at every end of day (passive breaches cured same day).

## 2. Solution Approach with Use Case
1. Daily: market moves and events fire (ENERGY restriction, 5 downgrades, 4 withdrawals of 20% NAV, monthly deposits, crash, rate shock, liquidity drought, stale feeds).
2. Risk monitor flags breaches; triggers (breach, 21-day calendar, >7% drift, cash flows) invoke Strategy.
3. Rebalancer builds liquidity-clamped orders; the gate evaluates the whole basket atomically.
4. Execution requires the gate's HMAC-SHA256 signature; rejections retry at 50%/25% scale.
5. An independent auditor re-verifies every account daily and appends to a hash-chained log.

Trade-offs: deterministic code enforces safety while agents only propose (provable vs. autonomous LLM execution). Atomic basket gating prevents deadlocks (e.g., selling to raise cash breaching a cash cap). Targets keep 10% buffers inside limits to absorb drift.

## 3. User Interface Design
CLI (`python -m pms`) prints JSON metrics and PASS/FAIL verdict, writing `reports/summary.json` and `reports/audit_log.jsonl`.

## 4. System Architecture & Technical Approach
- **Rules** (NAV-normalised): cash >= floor, no shorts, single-name cap (non-sovereign), class min/max bands, risk <= tolerance, no restricted sector/ESG, ex-ante vol sqrt(w^T Sigma w) <= limit. Output: violation vector v in R^9.
- **Gate**: per-order checks (finite positive qty, integer ids, tradable price, <=5% ADV, suitable buy, no short, unique order id) plus post-trade check (`v_after = 0` or `v_after <= v_before`). Gate computes slippage/fees directly so approved fills match booked fills.
- **Strategy**: class allocation, per-class water-filling under caps, then convex blend toward a low-vol safe portfolio (convex constraints preserve feasibility). IPS generation validates feasibility across future restriction/downgrade events.
- **Market**: multivariate Student-t (nu=5, 3 factors), 2x-vol stress, crash, rate shock, 10x ADV drought, 0.2% stale feeds (frozen). Shrinkage covariance (126-day sample + prior) refreshes monthly and on shocks.
- **LLM seat**: `AdvisorAgent` proposes tilts and rationale; output is sanitised (finite, clipped to [-1,1], shape-checked) and only nudges strategy scores. Default `stub` is deterministic/offline; `PMS_LLM_PROVIDER=openai` is optional with fallback.
- **Verification**: `auditor.py` re-implements all rules in plain Python (zero shared code); property tests assert equivalence. Ledger replay, HMAC approvals, SHA-256 chain.

## 5. Invariants, Concurrency & Edge Conditions
Guaranteed invariants (40 tests + runtime verdict): 0 EOD breach account-days; 0 trade-induced breaches; 0 unsuitable trades; 0 rogue baskets approved; ledger replay error <1e-6; no double fills; intact hash chain; deterministic audit head per seed.
Targeted cases: unsuitable/restricted buys, shorts, overspend, NaN/inf/bool inputs, liquidity/turnover caps, stale feeds, duplicate ids, forged signatures, atomic rejection, hostile advisor, small-client runs, 5 seeds, hypothesis fuzzing.
Concurrency: single-threaded for determinism; accounts are independent so production shards by client.

## 6. Empirical Benchmarks & Performance Metrics
Windows, Python 3.11.18, numpy 2.4.1 (hash-pinned), seed 7, 50 clients, 504 days, single thread, synthetic market.

| Metric | Gated | Ungated baseline |
|---|---|---|
| EOD breach account-days | **0** / 25,200 | 25,200 |
| Unsuitable trades | **0** (7,877 fills) | 3,019 |
| Trade-induced breaches | **0** | 278 |
| Rogue baskets approved | **0** / 1,341 | n/a |
| Passive breaches cured | 12 | n/a |
| Runtime (2 years) | ~6.3 s | ~6 s |
| Gate latency p50/p95/p99 | 247 / 454 / 516 us | |
| Ann. return / vol / Sharpe | 2.96% / 5.9% / -0.12 | |

Low Sharpe reflects conservative profiles vs. 3% risk-free in synthetic data; compliance is prioritised over alpha.

## 7. Trade-Off Analysis & Scalability Limits
- Componentwise non-worsening is conservative; 10% buffers trade return for safety (12 passive breaches).
- At 10x scale, bottlenecks are the per-account loop and O(n^2) auditor variance. Remediation: cross-account matrix ops, client-sharded queues, async auditor workers, shared cross-client ADV budget.
- Docker (`python:3.11.18-slim` digest-pinned, `--require-hashes`) verified on Linux CI (`make run` 21s, `make test` 13s).

## 8. AI Assistance Audit Log
Tools: Claude and Gemini via Antigravity. Bugs caught & fixed:
1. Gate HMAC initially omitted `basket.orders`, letting tampered order metadata reuse tokens; caught by forged-signature test and bound into HMAC.
2. `SimConfig.advisor` defaulted to `"stub"`, shadowing `PMS_LLM_PROVIDER`; fixed to `None` with regression test.
3. Monthly deposits sampled `size=15` unconditionally, crashing for `n_clients < 15`; fixed with `min(15, len(clients))`.
