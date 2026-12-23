"""Tests for quant math, slippage simulation, fee validation, NegRisk, and calibration."""
from datetime import datetime, timedelta, timezone

import pytest

from app.services.quant import (
    brier_skill_score,
    compute_ev_kelly,
    compute_implied_apr,
    compute_negrisk_summary,
    parse_fee_schedule,
    simulate_book_fill,
    wilson_ci,
)


def test_parse_fee_schedule_rejects_null_and_empty():
    assert parse_fee_schedule(None)["fee_known"] is False
    assert parse_fee_schedule({"feesEnabled": True, "feeSchedule": None})["fee_known"] is False
    assert parse_fee_schedule({"feesEnabled": True, "feeSchedule": {"rate": None, "exponent": 1}})["fee_known"] is False
    assert parse_fee_schedule({"feesEnabled": True, "feeSchedule": {"rate": "", "exponent": 1}})["fee_known"] is False
    assert parse_fee_schedule({"feesEnabled": True, "feeSchedule": {"rate": False, "exponent": 1}})["fee_known"] is False
    assert parse_fee_schedule({"feesEnabled": False, "feeSchedule": None}) == {
        "fee_known": True,
        "fees_enabled": False,
        "rate": 0.0,
        "exponent": 0.0,
    }
    valid = parse_fee_schedule({"feesEnabled": True, "feeSchedule": {"rate": 0.02, "exponent": 1}})
    assert valid["fee_known"] is True and valid["rate"] == 0.02 and valid["exponent"] == 1.0


def test_simulate_book_fill_buy_with_fees_and_slippage():
    asks = [
        {"price": 0.50, "size": 200},
        {"price": 0.55, "size": 300},
    ]
    res = simulate_book_fill(asks, side="BUY", amount=150, fee_rate=0.02, fee_exponent=1.0, fees_enabled=True)
    assert res["fee_known"] is True
    assert res["levels_consumed"] == 2
    assert res["vwap_price"] > 0.50
    assert res["worst_price"] == 0.55
    assert res["slippage_bps"] > 0
    assert res["fees_usdc"] > 0
    assert res["net_usdc"] == pytest.approx(150.0, abs=0.05)


def test_simulate_book_fill_reports_unfilled_remainder():
    bids = [{"price": 0.40, "size": 100}]
    res = simulate_book_fill(bids, side="SELL", amount=250, fees_enabled=False)
    assert res["shares"] == 100.0
    assert res["unfilled"] == 150.0
    assert res["gross_usdc"] == 40.0


def test_compute_ev_kelly_respects_fees_and_event_cap():
    res = compute_ev_kelly(
        fair_prob=0.60,
        exec_price=0.50,
        fee_per_share_usdc=0.01,
        side="BUY",
        bankroll=1000.0,
        max_event_pct=0.05,
        existing_event_exposure=20.0,
    )
    assert res["break_even_prob"] == pytest.approx(0.51)
    assert res["edge_pp"] == pytest.approx(9.0)
    assert res["ev_roi_pct"] > 17.0
    assert res["max_event_remaining_usdc"] == pytest.approx(30.0)
    assert res["capped_recommended_usdc"] == pytest.approx(30.0)


def test_compute_ev_kelly_zero_on_negative_edge():
    res = compute_ev_kelly(fair_prob=0.45, exec_price=0.50, fee_per_share_usdc=0.0, side="BUY", bankroll=1000.0)
    assert res["full_kelly_frac"] == 0.0
    assert res["capped_recommended_usdc"] == 0.0
    assert res["ev_roi_pct"] < 0


def test_compute_implied_apr():
    now = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)
    end = (now + timedelta(days=30)).isoformat()
    apr = compute_implied_apr(ask_price=0.95, end_date_iso=end, fee_per_share_usdc=0.0, now=now)
    assert apr["days_to_end"] == pytest.approx(30.0)
    assert apr["net_return_pct"] == pytest.approx(5.26, abs=0.02)
    assert apr["implied_apr_pct"] > 60.0


def test_compute_negrisk_summary_detects_arb_and_vig():
    arb = compute_negrisk_summary(
        [
            {"best_ask": 0.45, "best_bid": 0.44, "mid_price": 0.445, "closed": False},
            {"best_ask": 0.52, "best_bid": 0.50, "mid_price": 0.51, "closed": False},
        ]
    )
    assert arb["is_multi_outcome"] is True
    assert arb["sum_yes_ask"] == pytest.approx(0.97)
    assert arb["arb_opportunity"] is True
    assert arb["vig_warning"] is False

    vig = compute_negrisk_summary(
        [
            {"best_ask": 0.55, "best_bid": 0.50, "mid_price": 0.525, "closed": False},
            {"best_ask": 0.55, "best_bid": 0.50, "mid_price": 0.525, "closed": False},
        ]
    )
    assert vig["vig_warning"] is True
    assert vig["arb_opportunity"] is False


def test_wilson_ci_and_true_climatology_brier_skill():
    lo, hi = wilson_ci(8, 10)
    assert 0.45 < lo < 0.80 < hi < 0.98
    assert wilson_ci(0, 0) is None

    # Base rate p_bar = 0.8 -> reference BS = 0.16 (NOT hardcoded 0.25!)
    # Constant forecast 0.8 should score exactly 0.0 skill.
    assert brier_skill_score([0.8] * 10, [1] * 8 + [0] * 2) == pytest.approx(0.0)
    assert brier_skill_score([0.95] * 8 + [0.05] * 2, [1] * 8 + [0] * 2) > 0.95
