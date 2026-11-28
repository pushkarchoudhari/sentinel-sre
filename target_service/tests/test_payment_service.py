"""Unit & configuration sanity tests for the UPI Payment Gateway Service."""

from __future__ import annotations

import pathlib
import yaml

from target_service.payment_engine import calculate_settlement

SERVICE_DIR = pathlib.Path(__file__).resolve().parents[1]


def load_service_config() -> dict:
    with (SERVICE_DIR / "config.yaml").open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def test_card_checkout_with_promo() -> None:
    cfg = load_service_config()
    res = calculate_settlement(
        txn_id="TXN-CARD-01",
        amount_inr=2000.0,
        rail="CARD",
        promo_applied=True,
        config=cfg,
    )
    assert res.fee_inr == 6.0
    assert res.cashback_inr == 30.0
    assert res.net_settlement_inr == 1994.0


def test_upi_zero_mdr_checkout_with_promo_does_not_crash() -> None:
    """Critical regression check: UPI has 0 MDR fee and must never divide by zero."""
    cfg = load_service_config()
    res = calculate_settlement(
        txn_id="TXN-UPI-01",
        amount_inr=1500.0,
        rail="UPI",
        promo_applied=True,
        config=cfg,
    )
    assert res.fee_inr == 0.0
    assert res.net_settlement_inr == 1500.0
    assert res.fee_coverage_ratio >= 0.0
