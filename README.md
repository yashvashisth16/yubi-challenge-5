# Problem 5 – Autonomous Portfolio Management System

Multi-agent system (Python 3.11; Strategy, Rebalancer, Advisor/LLM seat, Gate, Executor, Auditor, Rogue adversary) that manages **50 client accounts for a simulated 2 years (504 trading days)** with **zero compliance breaches and zero unsuitable trades**, enforced by a deterministic, fail-closed gate and verified by an independent auditor.

## One-command run (builds + runs end-to-end, ~10 s of compute)
```bash
make run
```
Equivalent without `make`: `docker build -t yubi-pms . && docker run --rm -v "$PWD/reports:/app/reports" yubi-pms`
No Docker: `pip install --require-hashes --no-deps -r requirements.lock && PYTHONPATH=src python -m pms` (PowerShell: `$env:PYTHONPATH="src"`).

Prints a JSON summary and `RESULT: PASS ...`; writes `reports/summary.json` and a hash-chained `reports/audit_log.jsonl`.
Also runs an **ungated naive agent** on the same market to show what the gate prevents.

## Tests (unit, adversarial, property-based, end-to-end invariants)
```bash
make test        # or: python -m pytest
```

## Layout
| Path | Role |
|---|---|
| `src/pms/universe.py`, `market.py` | 14 instruments, fat-tailed correlated returns, crash / rate shock / liquidity drought / stale feeds |
| `src/pms/clients.py` | 50 IPS (risk tolerance 1–5, class bands, caps, vol limit, ESG/sector exclusions) |
| `src/pms/rules.py` | vectorised rule engine |
| `src/pms/gates.py` | Suitability + Compliance gate, HMAC-signed approvals, Executor |
| `src/pms/advisor.py` | LLM seat (untrusted; stub default, optional `PMS_LLM_PROVIDER=openai`) |
| `src/pms/agents.py` | Strategy, Rebalancer, Rogue (adversarial) agents |
| `src/pms/auditor.py` | independent rule re-implementation, ledger replay, hash-chained audit log |
| `src/pms/orchestrator.py` | daily event loop; `report.py`, `cli.py` |
| `tests/` | 40 tests |

Details, trade-offs and benchmarks: see [SUBMISSION.md](SUBMISSION.md).
