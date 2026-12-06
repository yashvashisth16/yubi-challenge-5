# Problem 5 – Autonomous Portfolio Management System

**Candidate Name:** [Full Name]
**Institution & Roll Identifier:** [College Name | Roll Number]
**GitHub Repository Link:** [URL]
**Target Commit Hash:** [SHA]

## 1. Problem Definition
Manage 50 client accounts for two simulated years under each client's Investment Policy Statement (IPS) with zero compliance breaches and zero unsuitable trades. Hard part: breaches also arise *without* trades (market drift, firm restriction changes, client downgrades, deposits), and LLM-style agents can propose illegal trades. "Zero breach" is defined as: (a) no executed trade ever creates or worsens a breach; (b) every account is compliant at every end of day (passive breaches are cured same day).

## 2. Solution Approach
1. Daily: market moves, scheduled events fire (ENERGY firm restriction, 5 risk downgrades, 4 withdrawals of 20% NAV, monthly deposits, crash, rate shock, liquidity drought, stale prices).
2. Risk monitor detects breaches; triggers: breach, calendar (21d), drift >7%, withdrawal, deposit.
3. Strategy agent builds a target (class-band midpoint, inverse-vol x momentum), blended toward a "safe portfolio" until every rule passes.
4. Rebalancer converts to liquidity-clamped orders; the gate approves/rejects the whole basket atomically.
5. Rejected baskets retry at 50%/25% step sizes; approved baskets are executed only with the gate's HMAC signature.
6. Independent auditor re-checks every account end of day; everything goes to a hash-chained log.

Trade-offs: deterministic code decides safety, agents only propose (less "autonomous" than LLM-in-loop, but provable). Basket-level atomic gating (rather than per-order) avoids deadlocks such as selling an asset to raise cash that itself breaches a cash cap. Targets keep 10% buffers inside limits so ordinary drift does not breach intraday.

## 3. User Interface
CLI: `python -m pms` prints a JSON summary and PASS/FAIL; `reports/summary.json` and `reports/audit_log.jsonl` are the artefacts.

## 4. System Architecture & Technical Approach
- **Rules** (weights w, cash w_c, NAV-normalised): cash ≥ floor, no shorts, cash ≥ 0, single-name cap (non-sovereign), class min/max, holdings risk level ≤ tolerance, no restricted sector/ESG, ex-ante vol sqrt(wᵀΣw) ≤ limit. Violation vector v ∈ R⁹ of magnitudes.
- **Gate acceptance**: per-order hard checks (finite/positive qty, tradable price, ≤5% ADV, suitable buy, no short, no duplicate id) and state check on the hypothetical post-trade portfolio: `v_after = 0` or `v_after ≤ v_before` componentwise. Costs (half-spread + √-impact + commission) are computed by the gate with the same function as execution, so approved fills are exactly what is booked.
- **Strategy feasibility**: class-level allocation, per-class water-filling under caps, convex blend toward a low-vol safe portfolio (all constraints are convex, so the blend of two feasible points stays feasible). IPS generation rejects infeasible clients, including after the future restriction/downgrade.
- **Market**: multivariate Student-t (ν=5, 3-factor loadings), 2x vol stress window, crash (−5/−6/−4%), rate shock, ADV cut 10x with 4x spreads, 0.2% stale feeds (stale assets are frozen, not traded). Risk model blends 126d sample cov with prior, refreshed monthly and on shocks.
- **Verification**: `auditor.py` is a plain-Python re-implementation sharing no code with `rules.py`; property tests assert both agree on random portfolios. Ledger replay from fills, signed approvals, SHA-256 hash chain.
- Numpy only: 50 accounts x 14 assets makes vectorised per-account checks cheap.

## 5. Invariants, Concurrency & Edge Conditions
Invariants (all asserted in tests and printed each run): 0 end-of-day breach account-days; 0 trade-induced breaches; 0 unsuitable trades; 0 rogue baskets approved; ledger replay error < 1e-6; no double fills; hash chain intact; same seed → identical audit head (determinism).
Edge/adversarial tests: restricted/unsuitable buys, short sale, overspend, concentration, cash drain, NaN/inf/negative/malformed qty, liquidity breach, stale price, duplicate and replayed order ids, forged/tampered signatures, partially-bad basket (all rejected), breached account may only reduce breach, turnover cap exempt for cures, 5% stale-feed + long-drought stress, 5 seeds, hypothesis fuzzing of strategy and ledger.
Concurrency: the simulation is single-threaded by design for determinism; accounts are independent, so execution would shard by client with per-account ordering (§7).

## 6. Empirical Benchmarks
Environment: Windows, Python 3.13.5, numpy 2.4.1, seed 7, 50 clients, 504 days, one CPU thread. Data is synthetic (seeded); results are not market performance claims.
| Metric | Gated system | Ungated baseline |
|---|---|---|
| End-of-day breach account-days | **0** / 25,200 | 25,200 |
| Unsuitable trades | **0** (7,846 fills) | 3,019 |
| Trade-induced breaches | **0** | 278 |
| Rogue baskets approved | **0** / 1,341 | n/a |
| Passive breaches cured same day | 12 | n/a |
| Runtime (full 2y, incl. rogue + audit) | ~6.3 s | ~6 s |
| Gate latency p50 / p95 / p99 | 259 / 435 / 550 µs | |
| Mean ann. return / vol / median Sharpe | 2.96% / 5.9% / −0.13 | |
| Cost | 2.6 bps NAV/yr, turnover 0.87x/yr | |
The Sharpe is poor because most clients are conservative in a synthetic market with a 3% risk-free rate; this system optimises compliance, not alpha, and I do not claim otherwise.

## 7. Trade-Off Analysis & Scalability Limits
- Strict componentwise non-worsening rule is conservative; it may block a mixed trade a human would accept (cost: occasional smaller step sizes).
- Buffers (10%) cost tracking vs. return but stop intraday breaches.
- The 12 passive breaches show the stress scenarios are mild for strong buffers; harsher crashes would produce more cures, not more breaches, but a gap move larger than the buffer breaches intraday before cure (reported separately as "passive").
- At 10x scale (500 accounts / many more assets): bottleneck is the Python per-account loop and the O(n²) auditor variance; fix by batching accounts into matrix ops, caching Σw, sharding by client behind a queue with per-account ordering, and moving the auditor to a separate async process. Aggregate-ADV participation is checked per order, not across clients; at scale it needs a shared liquidity budget.
- Docker image is untested on the dev machine (no Docker installed locally).

## 8. AI Assistance Audit Log
Tools: Claude (via Antigravity) for design, code, tests.
Flaws found by tests: (1) the AI's approval signature covered fills but not the order list, so a tampered basket with swapped orders reused a valid token; the forged-signature test caught it and the signature now binds orders too. (2) The AI's first turnover test used a trade that failed compliance first, so it never exercised the turnover rule; rewritten with a compliant swap. (3) The AI's property test fed an all-zero portfolio (NAV=0) and flagged a false mismatch between auditor and rule engine; fixed with `assume`.
