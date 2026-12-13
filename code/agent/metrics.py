"""Exact metric math: cost per outcome, rates, net value, status, secondary-limit checks."""
import math

STATUSES = ("confirmed", "pending", "unavailable", "partial_window", "projected")


def r2(x: float | None) -> float | None:
    """Round to 2 decimals the way the worked samples do (Python round: 6.625 -> 6.62); None stays None."""
    if x is None:
        return None
    return round(float(x), 2)


def cost_per_outcome(spend: float | None, outcomes: int | None) -> float | None:
    if spend is None or not outcomes:
        return None
    return r2(spend / outcomes)


def rate_pct(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or not denominator:
        return None
    return r2(100.0 * numerator / denominator)


def net_value(outcomes: int | None, unit_value: float | None, spend: float | None,
              incentive_cost: float | None = 0.0) -> float | None:
    """Outcomes x (unit value - per-outcome incentive) minus delivery spend."""
    if outcomes is None or unit_value is None or spend is None:
        return None
    return r2(outcomes * (unit_value - (incentive_cost or 0.0)) - spend)


def meets_limit(value: float | None, operator: str, limit: float | None) -> bool | None:
    """True/False when value can be judged, None when the evidence cannot establish it."""
    if value is None or limit is None:
        return None
    if operator == "<=":
        return value <= limit
    if operator == ">=":
        return value >= limit
    if operator == "<":
        return value < limit
    if operator == ">":
        return value > limit
    raise ValueError(f"unsupported operator: {operator}")


def projected_net_value(reservation_usd, outcomes, spend, contribution, incentive_cost=0.0):
    """Net value of booking `reservation_usd` under signed contribution terms, by the data's rule: projected whole
    outcomes = floor(reservation x historical outcomes per historical dollar); net = outcomes x (contribution -
    per-outcome incentive) - reservation. Returns (projected outcomes, net value) or (None, None)."""
    if not outcomes or not spend or contribution is None or reservation_usd is None:
        return None, None
    n = math.floor(reservation_usd * outcomes / spend + 1e-9)
    return n, r2(n * (contribution - (incentive_cost or 0.0)) - reservation_usd)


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


def fundable_cap(scope, limit, cost_per_outcome_value=None):
    """Cap (USD) for one ad x scope = min(scope max_spend, ad limit max_spend, remaining units x cost per outcome).

    Returns (cap or None when uncapped, binding constraint label). Ineligible scopes cap at 0.
    """
    if scope.get("eligible") is False:
        return 0.0, "ineligible_scope"
    cands = []
    if scope.get("max_spend_usd") is not None:
        cands.append((float(scope["max_spend_usd"]), "scope_max_spend"))
    if limit:
        if limit.get("max_spend_usd") is not None:
            cands.append((float(limit["max_spend_usd"]), "ad_limit_max_spend"))
        if limit.get("remaining_capacity") is not None and cost_per_outcome_value:
            cands.append((r2(limit["remaining_capacity"] * cost_per_outcome_value), "remaining_capacity_x_cost"))
    if not cands:
        return None, "none"
    return min(cands, key=lambda c: c[0])


def isolates_element(held_fixed_text):
    """True only when the held-fixed text covers audience, placement and offer."""
    t = (held_fixed_text or "").lower()
    return all(any(w in t for w in group) for group in
               (("audience",), ("placement", "channel", "platform"), ("offer",)))


def poisson_interval(k, z=1.959964):
    """95% interval for a Poisson count k (Garwood form with Wilson-Hilferty chi-square quantiles, no scipy)."""
    if k is None or k < 0:
        return None

    def chi2(df, zq):
        a = 2.0 / (9.0 * df)
        return df * (1 - a + zq * math.sqrt(a)) ** 3

    lo = 0.0 if k == 0 else chi2(2 * k, -z) / 2
    hi = 3.689 if k == 0 else chi2(2 * k + 2, z) / 2
    return lo, hi


def cpo_interval(spend, outcomes):
    """95% interval for cost per outcome treating the outcome count as Poisson; (low, high or None)."""
    if spend is None or not outcomes:
        return None
    lo_n, hi_n = poisson_interval(outcomes)
    return r2(spend / hi_n), (r2(spend / lo_n) if lo_n > 0 else None)
