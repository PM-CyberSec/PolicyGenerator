"""Financial risk quantification: SLE, ARO, ALE.

All figures are deterministic arithmetic on validated inputs. Units are the
organisation's reporting currency (the sample organisation uses EGP).
"""
from __future__ import annotations

import math

from . import validation


def sle(asset_value, exposure_factor) -> dict:
    """Single Loss Expectancy = Asset Value x Exposure Factor.

    SLE is the expected monetary loss from a single occurrence of a risk
    event against the asset.
    """
    av = validation.positive(asset_value, "asset_value")
    ef = validation.exposure_factor(exposure_factor, "exposure_factor")
    result = round(av * ef, 2)
    return {
        "asset_value": round(av, 2),
        "exposure_factor": round(ef, 4),
        "sle": result,
        "formula": "SLE = Asset Value x Exposure Factor",
        "currency": "reporting currency",
        "assumptions": [
            "Exposure factor is the fraction of asset value lost in one event (0-1).",
            "Asset value is the replacement or book value used for the assessment.",
        ],
    }


def ale(sle_value, aro) -> dict:
    """Annual Loss Expectancy = SLE x ARO.

    ARO (Annual Rate of Occurrence) is the expected number of occurrences
    per year. ALE is the expected annualised loss.
    """
    sle_v = validation.positive(sle_value, "sle")
    aro_v = validation.non_negative(aro, "aro")
    result = round(sle_v * aro_v, 2)
    return {
        "sle": round(sle_v, 2),
        "aro": round(aro_v, 4),
        "ale": result,
        "formula": "ALE = SLE x ARO",
        "currency": "reporting currency",
        "assumptions": [
            "ARO is the expected number of events per year (may be fractional).",
            "ALE assumes loss events are independent and identically distributed year to year.",
        ],
    }


def full_analysis(asset_value, exposure_factor, aro) -> dict:
    """Compute SLE, then ALE, in one call for convenience."""
    sle_result = sle(asset_value, exposure_factor)
    ale_result = ale(sle_result["sle"], aro)
    return {
        "sle": sle_result,
        "ale": ale_result,
        "annual_loss_expectancy": ale_result["ale"],
    }


def optimize_control_selection(candidates, budget) -> dict:
    """Select the optimal set of controls within a fixed budget.

    Classic 0/1 knapsack: each candidate control has a ``cost`` (EGP) and a
    ``value`` (its risk-reduction benefit, e.g. a 0-1 effectiveness credit or a
    monetary ALE reduction). The optimiser picks the subset whose total cost is
    <= ``budget`` and whose total value is maximised.

    ``candidates`` is a list of dicts with at least ``id``, ``name``, ``cost``
    and ``value``. Returns the chosen controls, total cost/value, and the
    remaining budget. Deterministic (dynamic programming) — never uses AI.
    """
    from . import validation

    budget_v = validation.non_negative(budget, "budget")
    items = []
    for i, c in enumerate(candidates or []):
        cost = validation.non_negative(c.get("cost", 0), f"candidates[{i}].cost")
        value = validation.non_negative(c.get("value", 0), f"candidates[{i}].value")
        items.append({
            "id": c.get("id", f"C-{i + 1:03d}"),
            "name": c.get("name", f"Control {i + 1}"),
            "cost": cost,
            "value": value,
            "risk_ids": c.get("risk_ids", []),
            "category": c.get("category", ""),
        })

    # Knapsack DP over integer budget units (EGP, rounded).
    #
    # A naive DP allocates O(budget) memory, so a user-supplied budget of
    # EGP 100,000,000 would try to build a 100M-cell table (and an n x 100M
    # boolean matrix). Scale the capacity down when the budget is large; the
    # final actual cost is verified against the real budget afterwards.
    MAX_CAPACITY = 200_000
    raw_cap = max(0, int(round(budget_v)))
    unit = 1
    if raw_cap > MAX_CAPACITY:
        unit = int(math.ceil(raw_cap / MAX_CAPACITY))
    cap = raw_cap // unit

    scaled_costs = []
    for it in items:
        scaled = int(round(it["cost"] / unit))
        if it["cost"] > 0 and scaled == 0:
            scaled = 1
        scaled_costs.append(scaled)

    n = len(items)
    # dp[w] = best value achievable with capacity w.
    dp = [0.0] * (cap + 1)
    keep = [[False] * (cap + 1) for _ in range(n)]
    for i, it in enumerate(items):
        c = scaled_costs[i]
        if c > cap:
            continue
        v = it["value"]
        for w in range(cap, c - 1, -1):
            cand = dp[w - c] + v
            if cand > dp[w]:
                dp[w] = cand
                keep[i][w] = True

    # Reconstruct chosen set.
    chosen = []
    w = cap
    for i in range(n - 1, -1, -1):
        if keep[i][w]:
            chosen.append(items[i])
            w -= scaled_costs[i]
    chosen.reverse()

    # The scaling above can round individual costs up; drop the weakest value
    # density items until the real EGP budget is respected.
    def _total_cost(selection) -> float:
        return sum(c["cost"] for c in selection)

    while chosen and _total_cost(chosen) > budget_v:
        drop = min(
            chosen,
            key=lambda c: (c["value"] / c["cost"]) if c["cost"] else float("inf"),
        )
        chosen.remove(drop)

    total_cost = round(sum(c["cost"] for c in chosen), 2)
    total_value = round(sum(c["value"] for c in chosen), 4)
    return {
        "budget": round(budget_v, 2),
        "currency": "EGP",
        "chosen": chosen,
        "chosen_count": len(chosen),
        "total_cost": total_cost,
        "total_value": total_value,
        "remaining_budget": round(budget_v - total_cost, 2),
        "utilization_percent": round((total_cost / budget_v) * 100, 2) if budget_v else 0.0,
        "method": "0/1 knapsack (dynamic programming)",
        "note": "Selects the highest-value control set within the fixed EGP budget.",
    }