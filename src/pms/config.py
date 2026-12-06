"""Central, immutable simulation configuration (every knob is explicit and seeded)."""
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class SimConfig:
    seed: int = 7
    n_clients: int = 50
    horizon_days: int = 504          # ~2 trading years
    warmup: int = 126                # history used for risk model / momentum

    # strategy / rebalancing
    rebalance_every: int = 21
    drift_trigger: float = 0.07
    vol_buffer: float = 0.90         # strategy targets stay inside 90% of the vol limit
    min_trade_frac: float = 0.0005

    # market microstructure
    participation: float = 0.05      # max order notional as fraction of ADV
    commission: float = 1e-4
    impact_k: float = 0.1
    p_stale: float = 0.002

    # scheduled stress scenarios (day index inside the horizon)
    crash_day: int = 200
    stress_len: int = 40
    rate_shock_day: int = 260
    drought_day: int = 350
    drought_len: int = 20
    restrict_day: int = 150          # firm adds ENERGY to restricted list
    downgrade_day: int = 300         # some clients' risk tolerance is cut by one notch
    withdraw_day: int = 400          # large withdrawals
    n_downgrades: int = 5
    n_withdrawals: int = 4
    withdraw_frac: float = 0.20

    # adversarial agent
    rogue_per_day: int = 3
    gated: bool = True               # False = naive baseline (no suitability/compliance gate)
    advisor: Optional[str] = None    # None -> PMS_LLM_PROVIDER env (default "stub") | openai | malicious
