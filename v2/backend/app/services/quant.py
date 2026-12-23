"""Quantitative pricing, slippage, EV/Kelly sizing, NegRisk arbitrage, and calibration helpers."""
from datetime import datetime, timezone
import math
from typing import Any


def parse_fee_schedule(trading: dict[str, Any] | None) -> dict[str, Any]:
    """Strictly parse Polymarket feeSchedule.

    Fixes v1 PB-019: null/empty/non-numeric rate or exponent NEVER coerces to 0.
    """
    if not isinstance(trading, dict):
        return {"fee_known": False, "fees_enabled": None, "rate": None, "exponent": None}

    fees_enabled = trading.get("feesEnabled")
    if fees_enabled is False:
        return {"fee_known": True, "fees_enabled": False, "rate": 0.0, "exponent": 0.0}

    schedule = trading.get("feeSchedule")
    if not isinstance(schedule, dict):
        return {"fee_known": False, "fees_enabled": fees_enabled, "rate": None, "exponent": None}

    raw_rate = schedule.get("rate")
    raw_exp = schedule.get("exponent")
    if raw_rate is None or raw_rate == "" or isinstance(raw_rate, bool):
        return {"fee_known": False, "fees_enabled": fees_enabled, "rate": None, "exponent": None}
    if raw_exp is None or raw_exp == "" or isinstance(raw_exp, bool):
        return {"fee_known": False, "fees_enabled": fees_enabled, "rate": None, "exponent": None}

    try:
        rate = float(raw_rate)
        exponent = float(raw_exp)
    except (TypeError, ValueError):
        return {"fee_known": False, "fees_enabled": fees_enabled, "rate": None, "exponent": None}

    if not (math.isfinite(rate) and 0.0 <= rate <= 1.0 and math.isfinite(exponent) and exponent >= 0.0):
        return {"fee_known": False, "fees_enabled": fees_enabled, "rate": None, "exponent": None}

    return {
        "fee_known": True,
        "fees_enabled": True if fees_enabled is None else bool(fees_enabled),
        "rate": rate,
        "exponent": exponent,
    }


def fee_per_share(price: float, fee_rate: float | None, fee_exponent: float | None, fees_enabled: bool | None) -> float:
    if fees_enabled is False:
        return 0.0
    if fee_rate is None or fee_exponent is None:
        return 0.0
    p = max(0.0, min(1.0, price))
    return float(fee_rate * ((p * (1.0 - p)) ** fee_exponent))


def simulate_book_fill(
    levels: list[dict[str, float]],
    side: str,
    amount: float,
    fee_rate: float | None = None,
    fee_exponent: float | None = None,
    fees_enabled: bool | None = None,
) -> dict[str, Any]:
    """Walk L2 order-book levels to simulate exact VWAP fill, fees, slippage, and unfilled remainder.

    - side == "BUY": `amount` is USDC budget (gross + fee <= amount); expects ascending `asks`.
    - side == "SELL": `amount` is share quantity to sell; expects descending `bids`.
    """
    side_u = side.upper()
    if side_u not in ("BUY", "SELL"):
        raise ValueError("side must be BUY or SELL")
    if amount <= 0 or not math.isfinite(amount):
        raise ValueError("amount must be positive")

    fee_known = fees_enabled is False or (fee_rate is not None and fee_exponent is not None)
    ordered = sorted(levels, key=lambda x: float(x["price"]), reverse=(side_u == "SELL"))
    best_price = float(ordered[0]["price"]) if ordered else None

    remaining = float(amount)
    shares = 0.0
    gross = 0.0
    fees = 0.0
    worst_price: float | None = None
    levels_consumed = 0

    for lvl in ordered:
        if remaining <= 1e-9:
            break
        price = float(lvl["price"])
        size = float(lvl["size"])
        if price <= 0 or price > 1.0 or size <= 0:
            continue
        f_ps = fee_per_share(price, fee_rate, fee_exponent, fees_enabled) if fee_known else 0.0
        if side_u == "BUY":
            eff_price = price + f_ps
            if eff_price <= 0:
                continue
            max_shares_here = remaining / eff_price
            filled = min(size, max_shares_here)
            cost = filled * price
            fee = filled * f_ps
            remaining -= cost + fee
        else:
            filled = min(size, remaining)
            cost = filled * price
            fee = filled * f_ps
            remaining -= filled

        if filled <= 0:
            continue
        shares += filled
        gross += cost
        fees += fee
        worst_price = price
        levels_consumed += 1

    vwap = (gross / shares) if shares > 0 else None
    slippage_bps: float | None = None
    if vwap is not None and best_price is not None and best_price > 0:
        if side_u == "BUY":
            slippage_bps = round(((vwap - best_price) / best_price) * 10_000.0, 1)
        else:
            slippage_bps = round(((best_price - vwap) / best_price) * 10_000.0, 1)

    net_usdc = (gross + fees) if side_u == "BUY" else max(0.0, gross - fees)
    return {
        "side": side_u,
        "requested_amount": round(amount, 4),
        "shares": round(shares, 4),
        "gross_usdc": round(gross, 4),
        "fees_usdc": round(fees, 4),
        "net_usdc": round(net_usdc, 4),
        "best_price": round(best_price, 6) if best_price is not None else None,
        "vwap_price": round(vwap, 6) if vwap is not None else None,
        "worst_price": round(worst_price, 6) if worst_price is not None else None,
        "slippage_bps": slippage_bps,
        "unfilled": round(max(0.0, remaining), 4),
        "levels_consumed": levels_consumed,
        "fee_known": fee_known,
    }


def compute_ev_kelly(
    fair_prob: float,
    exec_price: float,
    fee_per_share_usdc: float = 0.0,
    side: str = "BUY",
    bankroll: float = 1000.0,
    max_event_pct: float = 0.10,
    existing_event_exposure: float = 0.0,
) -> dict[str, Any]:
    """Compute fee-adjusted EV, break-even probability, and fractional Kelly stake."""
    if not (0.0 < fair_prob < 1.0):
        raise ValueError("fair_prob must be between 0 and 1 (exclusive)")
    if not (0.0 < exec_price < 1.0):
        raise ValueError("exec_price must be between 0 and 1 (exclusive)")
    if fee_per_share_usdc < 0 or not math.isfinite(fee_per_share_usdc):
        raise ValueError("fee_per_share_usdc must be >= 0")
    if bankroll < 0 or not math.isfinite(bankroll):
        raise ValueError("bankroll must be >= 0")

    side_u = side.upper()
    if side_u == "SELL":
        # Selling Yes at exec_price is economically identical to buying No at (1 - exec_price)
        p_win = 1.0 - fair_prob
        eff_cost = min(0.999999, (1.0 - exec_price) + fee_per_share_usdc)
    else:
        p_win = fair_prob
        eff_cost = min(0.999999, exec_price + fee_per_share_usdc)

    break_even = eff_cost
    edge_pp = (p_win - break_even) * 100.0
    ev_per_share = p_win - eff_cost
    ev_roi_pct = (ev_per_share / eff_cost) * 100.0

    # Binary odds b = net profit per dollar risked = (1 - eff_cost) / eff_cost
    net_odds_b = (1.0 - eff_cost) / eff_cost
    q_lose = 1.0 - p_win
    raw_kelly = ((net_odds_b * p_win) - q_lose) / net_odds_b if net_odds_b > 0 else 0.0
    full_kelly_frac = max(0.0, min(1.0, raw_kelly))

    full_usdc = bankroll * full_kelly_frac
    half_usdc = full_usdc * 0.5
    quarter_usdc = full_usdc * 0.25

    max_event_cap_usdc = max(0.0, (bankroll * max(0.0, min(1.0, max_event_pct))) - max(0.0, existing_event_exposure))
    capped_recommended = min(quarter_usdc, max_event_cap_usdc)

    return {
        "side": side_u,
        "implied_prob": round(exec_price, 6),
        "effective_cost": round(eff_cost, 6),
        "break_even_prob": round(break_even, 6),
        "edge_pp": round(edge_pp, 2),
        "ev_per_dollar": round(ev_per_share / eff_cost, 4),
        "ev_roi_pct": round(ev_roi_pct, 2),
        "full_kelly_frac": round(full_kelly_frac, 4),
        "full_kelly_usdc": round(full_usdc, 2),
        "half_kelly_usdc": round(half_usdc, 2),
        "quarter_kelly_usdc": round(quarter_usdc, 2),
        "max_event_remaining_usdc": round(max_event_cap_usdc, 2),
        "capped_recommended_usdc": round(capped_recommended, 2),
    }


def compute_implied_apr(
    ask_price: float | None,
    end_date_iso: str | None,
    fee_per_share_usdc: float = 0.0,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Compute annualized implied yield (carry APR) net of entry fee until endDate."""
    if ask_price is None or not end_date_iso or not (0.0 < ask_price < 1.0):
        return {"days_to_end": None, "net_return_pct": None, "implied_apr_pct": None}
    try:
        end_dt = datetime.fromisoformat(end_date_iso.replace("Z", "+00:00"))
        if end_dt.tzinfo is None:
            end_dt = end_dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return {"days_to_end": None, "net_return_pct": None, "implied_apr_pct": None}

    ref_now = now or datetime.now(timezone.utc)
    days = (end_dt - ref_now).total_seconds() / 86_400.0
    if days <= 0.01:
        return {"days_to_end": round(max(0.0, days), 2), "net_return_pct": None, "implied_apr_pct": None}

    cost = ask_price + max(0.0, fee_per_share_usdc)
    if cost >= 1.0 or cost <= 0.0:
        return {"days_to_end": round(days, 2), "net_return_pct": 0.0, "implied_apr_pct": 0.0}

    net_ret = (1.0 - cost) / cost
    apr = net_ret * (365.0 / days) * 100.0
    # Cap display sanity for ultra-short <1h expiries
    apr_capped = min(apr, 9999.9)
    return {
        "days_to_end": round(days, 2),
        "net_return_pct": round(net_ret * 100.0, 2),
        "implied_apr_pct": round(apr_capped, 1),
    }


def compute_negrisk_summary(markets: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute sum of Yes mids/asks and overround/Dutch-book arbitrage status across an event."""
    active = [m for m in markets if not m.get("closed")]
    if len(active) < 2:
        return {
            "outcome_count": len(active),
            "is_multi_outcome": False,
            "sum_yes_mid": None,
            "sum_yes_ask": None,
            "sum_yes_bid": None,
            "overround_bps": None,
            "arb_opportunity": False,
            "vig_warning": False,
        }

    mids = [m["mid_price"] for m in active if m.get("mid_price") is not None]
    asks = [m["best_ask"] for m in active if m.get("best_ask") is not None]
    bids = [m["best_bid"] for m in active if m.get("best_bid") is not None]

    sum_mid = round(sum(mids), 4) if len(mids) == len(active) else None
    sum_ask = round(sum(asks), 4) if len(asks) == len(active) else None
    sum_bid = round(sum(bids), 4) if len(bids) == len(active) else None

    overround_bps = round((sum_ask - 1.0) * 10_000.0, 1) if sum_ask is not None else (
        round((sum_mid - 1.0) * 10_000.0, 1) if sum_mid is not None else None
    )
    arb = sum_ask is not None and sum_ask < 0.995
    vig_warn = sum_ask is not None and sum_ask > 1.05

    return {
        "outcome_count": len(active),
        "is_multi_outcome": True,
        "sum_yes_mid": sum_mid,
        "sum_yes_ask": sum_ask,
        "sum_yes_bid": sum_bid,
        "overround_bps": overround_bps,
        "arb_opportunity": arb,
        "vig_warning": vig_warn,
    }


def wilson_ci(wins: int, total: int, z: float = 1.96) -> tuple[float, float] | None:
    """Return 95% Wilson score confidence interval (low, high) in [0, 1]."""
    if total <= 0 or wins < 0 or wins > total:
        return None
    p_hat = wins / total
    z2 = z * z
    denom = 1.0 + z2 / total
    center = (p_hat + z2 / (2.0 * total)) / denom
    half = (z / denom) * math.sqrt((p_hat * (1.0 - p_hat) + z2 / (4.0 * total)) / total)
    return round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)


def brier_skill_score(forecasts: list[float], outcomes: list[float]) -> float | None:
    """Compute true climatology Brier Skill Score: 1 - BS / (p_bar * (1 - p_bar))."""
    if not forecasts or len(forecasts) != len(outcomes):
        return None
    n = len(forecasts)
    bs = sum((float(f) - float(y)) ** 2 for f, y in zip(forecasts, outcomes)) / n
    p_bar = sum(float(y) for y in outcomes) / n
    bs_ref = p_bar * (1.0 - p_bar)
    if bs_ref <= 1e-12:
        return None
    return round(1.0 - (bs / bs_ref), 4)
