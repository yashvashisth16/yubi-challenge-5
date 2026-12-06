"""CLI: python -m pms [--seed N] [--out DIR] [--no-baseline]"""
import argparse
import dataclasses
import json
import sys

from .config import SimConfig
from .orchestrator import Simulation
from .report import summarize, verdict, write


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="pms")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", default="reports")
    ap.add_argument("--no-baseline", action="store_true", help="skip the ungated naive-agent comparison run")
    a = ap.parse_args(argv)
    cfg = SimConfig(seed=a.seed)

    sim = Simulation(cfg).run()
    s = summarize(sim)
    out = [s]
    if not a.no_baseline:
        base = Simulation(dataclasses.replace(cfg, gated=False)).run()
        out.append(summarize(base))
    write(out, sim, a.out)
    print(json.dumps(out, indent=2))
    ok = verdict(s)
    print("\n=== RESULT:", "PASS - zero breaches, zero unsuitable trades, 100% rogue orders blocked ==="
          if ok else "FAIL - invariant violated ===")
    if not a.no_baseline:
        b = out[1]["invariants"]
        print(f"Baseline (no gate) end-of-day breach account-days: {b['eod_breach_account_days']}, "
              f"unsuitable trades: {b['unsuitable_trades']}")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
