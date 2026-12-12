"""Monte Carlo simulation for risk exposure.

Simulates annualised loss by repeatedly sampling a loss-event frequency and,
for each simulated year, drawing a Poisson number of events and a loss
magnitude per event. Frequency and magnitude triples use PERT-style sampling.

The random seed is derived from a caller-supplied key so results are
reproducible: an auditor can re-run a simulation and get identical percentiles.
"""
from __future__ import annotations

import hashlib
import random

from . import validation, pert


def _seed_for(key: str) -> int:
    return int(hashlib.sha256(str(key).encode("utf-8")).hexdigest()[:12], 16)


def _sample_pert(rng: random.Random, triple, lam: float = 4.0) -> float:
    lo, mode, hi = triple
    if hi <= lo:
        return lo
    params = pert.pert_beta_params(lo, mode, hi, lam)
    a = params["alpha"]
    b = params["beta"]
    u = rng.betavariate(a, b)
    return lo + u * (hi - lo)


def _sample_poisson(rng: random.Random, lam: float) -> int:
    if lam <= 0:
        return 0
    if lam > 30:  # normal approximation for large rates
        return max(0, int(round(rng.gauss(lam, lam ** 0.5))))
    limit = pow(2.718281828459045, -lam)
    k = 0
    p = 1.0
    while True:
        k += 1
        p *= rng.random()
        if p <= limit:
            return k - 1


def simulate(
    frequency_triple,
    magnitude_triple,
    *,
    iterations: int = 10000,
    seed_key: str = "default",
    frequency_scale: float = 1.0,
    magnitude_scale: float = 1.0,
) -> dict:
    """Run a Monte Carlo simulation of annualised loss.

    frequency_triple = (min, likely, max) loss events per year (ARO)
    magnitude_triple = (min, likely, max) loss per event, in reporting currency

    Returns mean / median / P90 / P95 annual loss, probability of loss, and a
    loss-exceedance curve, plus all validation assumptions.
    """
    freq = validation.triple(frequency_triple, "frequency_triple")
    mag = validation.triple(magnitude_triple, "magnitude_triple")
    n = validation.iterations(iterations, "iterations")
    freq_scale = validation.non_negative(frequency_scale, "frequency_scale")
    mag_scale = validation.non_negative(magnitude_scale, "magnitude_scale")

    freq = tuple(x * freq_scale for x in freq)
    mag = tuple(x * mag_scale for x in mag)

    rng = random.Random(_seed_for(seed_key))
    losses = []
    for _ in range(n):
        lam = _sample_pert(rng, freq)
        events = _sample_poisson(rng, lam)
        total = 0.0
        for _ in range(events):
            total += _sample_pert(rng, mag)
        losses.append(total)

    losses.sort()

    def pct(p: float) -> float:
        if not losses:
            return 0.0
        idx = min(len(losses) - 1, int(p * len(losses)))
        return losses[idx]

    mean = sum(losses) / len(losses) if losses else 0.0
    prob_loss = sum(1 for x in losses if x > 0) / len(losses) if losses else 0.0

    exceedance = []
    for i in range(0, 21):
        q = i / 20
        exceedance.append({
            "loss": round(pct(q), 2),
            "probability_exceeding": round(1 - q, 3),
        })

    # Deterministic textbook comparison figure (ARO x SLE at the "likely" point).
    ale_simple = round(freq[1] * mag[1], 2)

    return {
        "samples": n,
        "seed_key": str(seed_key),
        "ale_mean": round(mean, 2),
        "ale_median": round(pct(0.5), 2),
        "ale_p90": round(pct(0.9), 2),
        "ale_p95": round(pct(0.95), 2),
        "ale_max": round(losses[-1], 2) if losses else 0.0,
        "probability_of_loss": round(prob_loss, 4),
        "sle_likely": round(mag[1], 2),
        "aro_likely": round(freq[1], 4),
        "ale_simple_aro_x_sle": ale_simple,
        "exceedance_curve": exceedance,
        "assumptions": [
            "Frequency (events/year) and magnitude (loss/event) are sampled from PERT distributions defined by (min, likely, max) triples.",
            "Number of events per year follows a Poisson distribution with the sampled frequency as its mean.",
            "The random seed is derived from seed_key, so results are reproducible.",
            f"Results are based on {n} simulation iterations.",
        ],
    }


def from_sle_aro(sle, aro, iterations: int = 1000, seed_key: str = "default",
                 spread: float = 0.3) -> dict:
    """Reproducible Monte Carlo from a single SLE and ARO.

    Used when a risk has a valid SLE (single loss expectancy) and ARO (annual
    rate of occurrence) but no explicit frequency/magnitude triples:

      * loss magnitude per event ~ PERT/triangular within +/- ``spread`` of SLE
      * number of events per year ~ Poisson(ARO) (via the PERT-sampled rate)

    Returns the same percentile structure as :func:`simulate`, including
    ``ale_p90`` (the 90th-percentile annualised loss).
    """
    from . import validation

    sle_v = validation.positive(sle, "sle")
    aro_v = validation.non_negative(aro, "aro")
    n = validation.iterations(iterations, "iterations")
    spread = validation.non_negative(spread, "spread")

    mag_lo = max(0.0, sle_v * (1 - spread))
    mag_hi = sle_v * (1 + spread)
    freq = [max(0.0, aro_v * (1 - spread)), aro_v, aro_v * (1 + spread)]
    mag = [mag_lo, sle_v, mag_hi]

    result = simulate(freq, mag, iterations=n, seed_key=seed_key)
    result["method"] = "sle_aro"
    result["sle"] = round(sle_v, 2)
    result["aro"] = round(aro_v, 4)
    result["spread"] = spread
    result["assumptions"].extend([
        "Loss magnitude is modelled as a PERT distribution within +/- "
        f"{int(spread * 100)}% of the SLE.",
        "Event frequency is modelled as Poisson with the ARO as its mean.",
        "Derived from SLE and ARO because explicit frequency/magnitude triples were not provided.",
    ])
    return result