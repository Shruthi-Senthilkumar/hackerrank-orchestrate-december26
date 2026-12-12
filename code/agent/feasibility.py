"""Code-computed test feasibility: cost, budget fit and result date. The model never writes these fields."""
import datetime
import math


def _whole(x):
    return int(x) if float(x) == int(x) else round(float(x), 2)


def result_date(parsed):
    """Result date by the data's rule: start date is day zero, add full delivery days, then full review days.

    Returns (date or None, details dict). Needs test_start_date, required_per_arm, daily_capacity_per_arm and
    review_days from the signed quote; any gap returns None.
    """
    need = (parsed.test_start_date, parsed.required_per_arm, parsed.daily_capacity_per_arm, parsed.review_days)
    if any(v is None for v in need) or not parsed.daily_capacity_per_arm:
        return None, {}
    delivery_days = math.ceil(parsed.required_per_arm / parsed.daily_capacity_per_arm)
    start = datetime.date.fromisoformat(parsed.test_start_date)
    ready = start + datetime.timedelta(days=delivery_days + int(math.ceil(parsed.review_days)))
    return ready, {"test_start_date": parsed.test_start_date, "delivery_days": delivery_days,
                   "review_days": _whole(parsed.review_days), "result_ready_on": ready.isoformat()}


def fields(req, parsed, rollout_total, n_arms):
    """Feasibility fields for one proposed comparison; returns (dict, notes). Empty dict when nothing is priced."""
    out, notes = {}, []
    per_arm = parsed.per_arm_test_cost_usd
    fees = sum(f.usd for f in parsed.one_time_fees)
    available = round(float(req["budget_usd"] or 0) - float(rollout_total), 2)
    if per_arm is not None:
        arms = max(n_arms, parsed.number_of_arms or 2)
        cost = round(per_arm * arms + fees, 2)
        out.update(estimated_cost_usd=_whole(cost), available_for_test_usd=_whole(available),
                   fits_budget=cost <= available + 1e-9)
        notes.append(f"test cost: {arms} arms x {per_arm} + fees {fees} = {cost} vs available {available}")
    if parsed.required_per_arm is not None and parsed.available_per_arm is not None:
        out.update(required_per_arm=_whole(parsed.required_per_arm), available_per_arm=_whole(parsed.available_per_arm),
                   enough_sample=parsed.required_per_arm <= parsed.available_per_arm)
    if parsed.result_needed_by:
        ready, details = result_date(parsed)
        if ready is None:
            notes.append("result_needed_by given but start date, sample size, capacity or review days are missing: "
                         "fits_deadline left unset")
        else:
            out.update(details)
            out.update(result_needed_by=parsed.result_needed_by,
                       fits_deadline=ready.isoformat() <= parsed.result_needed_by)
            notes.append(f"result ready {ready.isoformat()} vs needed {parsed.result_needed_by}")
    return out, notes
