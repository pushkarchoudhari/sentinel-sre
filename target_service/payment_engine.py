"""Core UPI & Card payment processing engine for SentinelSRE target microservice."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class PaymentResult:
    txn_id: str
    rail: str
    amount_inr: float
    fee_inr: float
    cashback_inr: float
    net_settlement_inr: float
    fee_coverage_ratio: float
    release_version: str


def calculate_settlement(
    txn_id: str,
    amount_inr: float,
    rail: str,
    promo_applied: bool,
    config: dict[str, Any],
) -> PaymentResult:
    """Computes merchant settlement, MDR fees, and promotional cashback."""
    if amount_inr <= 0:
        raise ValueError("Transaction amount must be positive")

    rules = config.get("payment_rules", {})
    rail_norm = rail.strip().upper()

    if rail_norm == "UPI":
        fee_bps = float(rules.get("upi_zero_mdr_bps", 0))
    else:
        fee_bps = float(rules.get("standard_mdr_bps", 30))

    fee_inr = round(amount_inr * (fee_bps / 10000.0), 2)

    cashback_pct = float(rules.get("promo_cashback_pct", 0.0)) if promo_applied else 0.0
    cashback_inr = round(amount_inr * (cashback_pct / 100.0), 2)

    # Safe guard for Zero-MDR rails (e.g., UPI where fee_inr == 0.0)
    if fee_inr > 0:
        fee_coverage_ratio = round(cashback_inr / fee_inr, 4)
    else:
        fee_coverage_ratio = 0.0

    net_settlement_inr = round(amount_inr - fee_inr, 2)

    return PaymentResult(
        txn_id=txn_id,
        rail=rail_norm,
        amount_inr=round(amount_inr, 2),
        fee_inr=fee_inr,
        cashback_inr=cashback_inr,
        net_settlement_inr=net_settlement_inr,
        fee_coverage_ratio=fee_coverage_ratio,
        release_version=str(config.get("release_version", "unknown")),
    )
