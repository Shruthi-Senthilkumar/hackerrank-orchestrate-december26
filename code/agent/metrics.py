"""Exact metric math: cost per outcome, rates, net value, status, secondary-limit checks."""
import math
from decimal import ROUND_HALF_UP, Decimal

STATUSES = ("confirmed", "pending", "unavailable", "partial_window", "projected")


def r2(x):
    """Round half up to 2 decimals; None stays None."""
    if x is None:
        return None
    return float(Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def cost_per_outcome(spend, outcomes):
    if spend is None or not outcomes:
        return None
    return r2(spend / outcomes)


def rate_pct(numerator, denominator):
    if numerator is None or not denominator:
        return None
    return r2(100.0 * numerator / denominator)


def net_value(outcomes, unit_value, spend, incentive_cost=0.0):
    """Outcomes x (unit value - per-outcome incentive) minus delivery spend."""
    if outcomes is None or unit_value is None or spend is None:
        return None
    return r2(outcomes * (unit_value - (incentive_cost or 0.0)) - spend)


def meets_limit(value, operator, limit):
    """True/False when value can be judged, None when the evidence cannot establish it."""
    if value is None or limit is None:
        return None
    if operator == "<=":
        return value <= limit
    if operator == ">=":
        return value >= limit
    raise ValueError(f"unsupported operator: {operator}")


def wilson(numerator, denominator, z=1.96):
    """Wilson 95% interval for a rate, in percent; None when the denominator is zero."""
    if numerator is None or not denominator:
        return None
    p = numerator / denominator
    d = 1 + z * z / denominator
    centre = (p + z * z / (2 * denominator)) / d
    half = z * math.sqrt(p * (1 - p) / denominator + z * z / (4 * denominator ** 2)) / d
    return r2(100 * max(0.0, centre - half)), r2(100 * min(1.0, centre + half))


def combine_status(statuses):
    """Worst-case status of pooled parts: any pending/unavailable/partial taints the pool."""
    statuses = list(statuses)
    if not statuses:
        return "unavailable"
    for s in ("unavailable", "pending", "partial_window", "projected"):
        if s in statuses:
            return s
    return "confirmed"


def pool(parts):
    """Sum count parts ({'value','status'}); the pooled value is None unless all confirmed."""
    status = combine_status(p["status"] for p in parts)
    if status != "confirmed":
        return {"value": None, "status": status}
    return {"value": sum(p["value"] for p in parts), "status": "confirmed"}
