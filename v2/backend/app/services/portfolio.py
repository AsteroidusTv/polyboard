"""Portfolio and trade-history reconciliation.

Fixes v1 PB-001 (redeemed payout double-counting), PB-004 (pre-fee mislabeled as Net P&L),
and PB-037 (single incomplete row blanking all KPI totals).
"""
from collections import defaultdict
import math
from typing import Any


def _num(val: Any) -> float | None:
    if val is None or val == "" or isinstance(val, bool):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def reconcile_portfolio(
    open_positions: list[dict[str, Any]],
    closed_positions: list[dict[str, Any]],
    activity: list[dict[str, Any]],
    activity_truncated: bool = False,
) -> dict[str, Any]:
    """Reconcile open/claimable/closed positions with activity without double-counting redeems."""
    redeems_by_token: dict[str, float] = defaultdict(float)
    fees_paid_usdc = 0.0
    fees_seen = False
    trades_out: list[dict[str, Any]] = []

    for row in activity:
        rtype = str(row.get("type") or "").upper()
        token = str(row.get("asset") or row.get("tokenId") or row.get("token_id") or "")
        usdc = _num(row.get("usdcSize") if "usdcSize" in row else row.get("usdc_size"))
        size = _num(row.get("size"))
        price = _num(row.get("price"))
        fee = _num(row.get("fee") if "fee" in row else row.get("feeUsdc"))
        if fee is not None:
            fees_paid_usdc += fee
            fees_seen = True

        if rtype == "REDEEM" and token and usdc is not None:
            redeems_by_token[token] += max(0.0, usdc)

        if rtype in ("TRADE", "REDEEM"):
            trades_out.append(
                {
                    "timestamp": int(_num(row.get("timestamp")) or 0),
                    "type": rtype,
                    "side": str(row.get("side") or "").upper(),
                    "title": str(row.get("title") or ""),
                    "outcome": str(row.get("outcome") or ""),
                    "slug": str(row.get("slug") or ""),
                    "event_slug": str(row.get("eventSlug") or row.get("event_slug") or ""),
                    "token_id": token,
                    "size": round(size, 4) if size is not None else None,
                    "price": round(price, 6) if price is not None else None,
                    "gross_usdc": round(usdc, 4) if usdc is not None else None,
                    "fee_usdc": round(fee, 4) if fee is not None else None,
                    "tx_hash": str(row.get("transactionHash") or row.get("tx_hash") or ""),
                }
            )

    trades_out.sort(key=lambda r: r["timestamp"], reverse=True)

    normalized_open: list[dict[str, Any]] = []
    event_exposure: dict[str, dict[str, Any]] = {}

    open_value_sum = 0.0
    open_cost_sum = 0.0
    claimable_sum = 0.0
    priced_count = 0
    unrealized_sum = 0.0

    for pos in open_positions:
        size = _num(pos.get("size") if "size" in pos else pos.get("current_size")) or 0.0
        if size <= 1e-6:
            continue
        token = str(pos.get("asset") or pos.get("token_id") or "")
        event_slug = str(pos.get("eventSlug") or pos.get("event_slug") or pos.get("slug") or "unknown")
        title = str(pos.get("title") or "")
        outcome = str(pos.get("outcome") or "")
        redeemable = bool(pos.get("redeemable") or str(pos.get("status") or "").upper() == "REDEEMABLE")
        avg_price = _num(pos.get("avgPrice") if "avgPrice" in pos else pos.get("avg_price"))
        cur_price = _num(pos.get("curPrice") if "curPrice" in pos else pos.get("current_price"))
        cost = _num(pos.get("initialValue") if "initialValue" in pos else pos.get("entry_cost_usdc"))
        raw_value = _num(pos.get("currentValue") if "currentValue" in pos else pos.get("current_value"))
        if cost is None and avg_price is not None:
            cost = avg_price * size
        if raw_value is None and cur_price is not None:
            raw_value = cur_price * size

        # Anti-double-count guard (PB-001): if this token has already been redeemed in activity,
        # never count both the redeemed cash AND the full stale claimable balance.
        redeemed_so_far = redeems_by_token.get(token, 0.0)
        effective_value = raw_value
        if redeemable and raw_value is not None and redeemed_so_far > 0:
            max_payout = size  # $1/share max gross payout on binary resolution
            effective_value = max(0.0, min(raw_value, max_payout - redeemed_so_far))
            if effective_value <= 0.01:
                # Fully redeemed already; skip duplicate open/claimable row
                continue

        if effective_value is not None:
            priced_count += 1
            if redeemable:
                claimable_sum += effective_value
            else:
                open_value_sum += effective_value
        if cost is not None:
            open_cost_sum += cost
        if effective_value is not None and cost is not None:
            pnl = effective_value - cost
            unrealized_sum += pnl
        else:
            pnl = None

        item = {
            "token_id": token,
            "slug": str(pos.get("slug") or ""),
            "event_slug": event_slug,
            "title": title,
            "outcome": outcome,
            "size": round(size, 4),
            "avg_price": round(avg_price, 6) if avg_price is not None else None,
            "current_price": round(cur_price, 6) if cur_price is not None else None,
            "cost_usdc": round(cost, 2) if cost is not None else None,
            "value_usdc": round(effective_value, 2) if effective_value is not None else None,
            "unrealized_pnl": round(pnl, 2) if pnl is not None else None,
            "redeemable": redeemable,
            "redeemed_usdc": round(redeemed_so_far, 2),
        }
        normalized_open.append(item)

        if effective_value is not None and effective_value > 0:
            grp = event_exposure.setdefault(
                event_slug,
                {"event_slug": event_slug, "title": title, "value_usdc": 0.0, "positions": 0},
            )
            grp["value_usdc"] += effective_value
            grp["positions"] += 1

    realized_gross = 0.0
    wins = 0
    losses = 0
    gross_gains = 0.0
    gross_losses = 0.0
    for cpos in closed_positions:
        rpnl = _num(cpos.get("realizedPnl") if "realizedPnl" in cpos else cpos.get("realized_pnl"))
        if rpnl is None:
            continue
        realized_gross += rpnl
        if rpnl > 0:
            wins += 1
            gross_gains += rpnl
        elif rpnl < 0:
            losses += 1
            gross_losses += abs(rpnl)

    total_positions_value = open_value_sum + claimable_sum
    exposure_list = sorted(event_exposure.values(), key=lambda x: x["value_usdc"], reverse=True)
    for grp in exposure_list:
        grp["value_usdc"] = round(grp["value_usdc"], 2)
        grp["pct_of_equity"] = round((grp["value_usdc"] / total_positions_value) * 100.0, 1) if total_positions_value > 0 else 0.0

    decided = wins + losses
    win_rate = round((wins / decided) * 100.0, 1) if decided > 0 else None
    profit_factor = round(gross_gains / gross_losses, 2) if gross_losses > 0 else None
    realized_net = realized_gross - fees_paid_usdc if fees_seen else None

    return {
        "kpis": {
            "open_value_usdc": round(open_value_sum, 2),
            "claimable_usdc": round(claimable_sum, 2),
            "total_positions_value_usdc": round(total_positions_value, 2),
            "open_cost_usdc": round(open_cost_sum, 2),
            "unrealized_gross_pnl": round(unrealized_sum, 2),
            "realized_gross_pnl": round(realized_gross, 2),
            "fees_paid_usdc": round(fees_paid_usdc, 2) if fees_seen else None,
            "realized_net_pnl": round(realized_net, 2) if realized_net is not None else None,
            "priced_positions": priced_count,
            "total_open_positions": len(normalized_open),
            "win_rate_pct": win_rate,
            "profit_factor": profit_factor,
            "wins": wins,
            "losses": losses,
            "activity_truncated": activity_truncated,
        },
        "open_positions": sorted(normalized_open, key=lambda x: x["value_usdc"] or 0.0, reverse=True),
        "event_exposure": exposure_list,
        "recent_trades": trades_out,
    }
