"""Statistics used by the measuring and reporting tools. Standard library only."""
import math
import random

MIN_SAMPLES = 10  # below this, no verdict is given


def percentile(values, p):
    """Nearest-rank percentile."""
    ordered = sorted(values)
    if not ordered:
        raise ValueError("percentile of no values")
    return ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)]


def describe(values):
    return {"n": len(values), **{f"p{p}": round(percentile(values, p), 2) for p in (50, 95, 99)}}


def compare(baseline, optimised, margin_ms, rounds=2000, seed=1):
    """Change in the median with a 95% bootstrap interval.

    "faster"/"slower" only if the whole interval is beyond margin_ms; "insufficient" below MIN_SAMPLES.
    """
    out = {"n_baseline": len(baseline), "n_optimised": len(optimised), "margin_ms": margin_ms}
    if min(len(baseline), len(optimised)) < MIN_SAMPLES:
        return {**out, "result": "insufficient"}
    rng = random.Random(seed)
    diffs = [percentile(rng.choices(optimised, k=len(optimised)), 50)
             - percentile(rng.choices(baseline, k=len(baseline)), 50) for _ in range(rounds)]
    low, high = percentile(diffs, 2.5), percentile(diffs, 97.5)
    result = "faster" if high < -margin_ms else "slower" if low > margin_ms else "unclear"
    return {**out, "result": result, "delta_ms": round(percentile(optimised, 50) - percentile(baseline, 50), 2),
            "low_ms": round(low, 2), "high_ms": round(high, 2)}


def verdict(startup, visit):
    """One sentence from the two comparisons. Either may be None."""
    startup_result = startup and startup["result"]
    visit_result = visit and visit["result"]
    if visit_result == "faster":
        return "The first visit got faster."
    if visit_result == "slower":
        return "The first visit got slower."
    if startup_result == "faster":
        return "Startup got faster. An effect on visitors has not been shown."
    if startup_result == "slower":
        return "Startup got slower. An effect on visitors has not been shown."
    if startup_result == "unclear":
        return "No clear change in startup. An effect on visitors has not been shown."
    if "insufficient" in (startup_result, visit_result):
        return "Not enough samples to say."
    return "No clear change."
