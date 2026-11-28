"""Golden baseline and 3 distinct production chaos scenarios for live demos."""

from __future__ import annotations

import pathlib
from typing import Any

CLEAN_CONFIG_YAML = """# SentinelSRE Target Microservice Runtime Configuration
service_name: upi-payment-gateway
release_version: v2.4.0-stable

payment_rules:
  default_currency: INR
  standard_mdr_bps: 30          # 0.30% fee for standard card/wallet rails
  upi_zero_mdr_bps: 0           # 0.00% fee per UPI Zero-MDR mandate
  promo_cashback_pct: 1.5       # 1.5% promotional cashback reward

performance:
  batch_settlement_enabled: true
  ledger_sync_delay_ms: 12      # Fast async write-ahead log latency (ms)
  db_pool_size: 32
  upstream_timeout_ms: 800

slo_targets:
  max_error_rate_pct: 0.5
  max_p99_latency_ms: 150.0
"""

CLEAN_PAYMENT_ENGINE_PY = '''"""Core UPI & Card payment processing engine for SentinelSRE target microservice."""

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
'''

# ---------------------------------------------------------------------------
# SCENARIO 1: UPI Zero-MDR Divide-by-Zero Crash + Slow Ledger Sync (Default)
# ---------------------------------------------------------------------------
SCENARIO_1_CONFIG = """# SentinelSRE Target Microservice Runtime Configuration
service_name: upi-payment-gateway
release_version: v2.4.1-upi-crash

payment_rules:
  default_currency: INR
  standard_mdr_bps: 30          # 0.30% fee for standard card/wallet rails
  upi_zero_mdr_bps: 0           # 0.00% fee per UPI Zero-MDR mandate
  promo_cashback_pct: 1.5       # 1.5% promotional cashback reward

performance:
  batch_settlement_enabled: false
  ledger_sync_delay_ms: 210     # Regression: synchronous blocking disk flush per txn (ms)
  db_pool_size: 4
  upstream_timeout_ms: 800

slo_targets:
  max_error_rate_pct: 0.5
  max_p99_latency_ms: 150.0
"""

SCENARIO_1_ENGINE = CLEAN_PAYMENT_ENGINE_PY.replace(
    """    # Safe guard for Zero-MDR rails (e.g., UPI where fee_inr == 0.0)
    if fee_inr > 0:
        fee_coverage_ratio = round(cashback_inr / fee_inr, 4)
    else:
        fee_coverage_ratio = 0.0""",
    """    # Regression in v2.4.1: unguarded division crashes Zero-MDR UPI rails (fee_inr == 0.0)!
    fee_coverage_ratio = round(cashback_inr / fee_inr, 4)""",
)

# ---------------------------------------------------------------------------
# SCENARIO 2: Card Config Key Drift (`KeyError`) + Unbatched Retry Storm
# ---------------------------------------------------------------------------
SCENARIO_2_CONFIG = """# SentinelSRE Target Microservice Runtime Configuration
service_name: upi-payment-gateway
release_version: v2.4.2-schema-drift

payment_rules:
  default_currency: INR
  standard_mdr_bps: 30          # 0.30% fee for standard card/wallet rails
  upi_zero_mdr_bps: 0           # 0.00% fee per UPI Zero-MDR mandate
  promo_cashback_pct: 1.5       # 1.5% promotional cashback reward

performance:
  batch_settlement_enabled: false
  ledger_sync_delay_ms: 195     # Regression: retry backoff delay blocking checkout loop (ms)
  db_pool_size: 6
  upstream_timeout_ms: 800

slo_targets:
  max_error_rate_pct: 0.5
  max_p99_latency_ms: 150.0
"""

SCENARIO_2_ENGINE = CLEAN_PAYMENT_ENGINE_PY.replace(
    '        fee_bps = float(rules.get("standard_mdr_bps", 30))',
    '        # Regression in v2.4.2: typo lookup raises KeyError on every CARD transaction!\n'
    '        fee_bps = float(rules["card_merchant_bps"])',
)

# ---------------------------------------------------------------------------
# SCENARIO 3: Promo Cashback 100x Multiplier Overflow + Sync Contention
# ---------------------------------------------------------------------------
SCENARIO_3_CONFIG = """# SentinelSRE Target Microservice Runtime Configuration
service_name: upi-payment-gateway
release_version: v2.4.3-promo-overflow

payment_rules:
  default_currency: INR
  standard_mdr_bps: 30          # 0.30% fee for standard card/wallet rails
  upi_zero_mdr_bps: 0           # 0.00% fee per UPI Zero-MDR mandate
  promo_cashback_pct: 1.5       # 1.5% promotional cashback reward

performance:
  batch_settlement_enabled: false
  ledger_sync_delay_ms: 205     # Regression: synchronous lock wait per settlement (ms)
  db_pool_size: 4
  upstream_timeout_ms: 800

slo_targets:
  max_error_rate_pct: 0.5
  max_p99_latency_ms: 150.0
"""

SCENARIO_3_ENGINE = CLEAN_PAYMENT_ENGINE_PY.replace(
    '    cashback_inr = round(amount_inr * (cashback_pct / 100.0), 2)',
    '    # Regression in v2.4.3: forgot /100.0 divisor -> computes 150% cashback and aborts!\n'
    '    cashback_inr = round(amount_inr * cashback_pct, 2)\n'
    '    if cashback_inr > amount_inr:\n'
    '        raise RuntimeError(f"Promo cashback {cashback_inr} exceeds txn amount {amount_inr}")',
)

CHAOS_SCENARIOS: dict[str, dict[str, Any]] = {
    "upi_zero_mdr": {
        "id": "upi_zero_mdr",
        "name": "Scenario 1: UPI Zero-Fee Crash + Slow DB Sync",
        "release": "v2.4.1-upi-crash",
        "short_story": "Release v2.4.1 divides promo cashback by ₹0 UPI fee (ZeroDivisionError) and slows DB sync to 210ms.",
        "config_yaml": SCENARIO_1_CONFIG,
        "payment_engine_py": SCENARIO_1_ENGINE,
        "immunize_test_py": '''"""Auto-generated by SentinelSRE to permanently immunize Zero-MDR UPI boundary cases."""

import pathlib
import yaml
from target_service.payment_engine import calculate_settlement

CFG = yaml.safe_load((pathlib.Path(__file__).resolve().parents[1] / "config.yaml").read_text(encoding="utf-8"))


def test_immunize_upi_micro_and_high_value_zero_mdr() -> None:
    for amt in (1.0, 499.50, 99999.0):
        res = calculate_settlement("TXN-IMM-UPI", amt, "upi", promo_applied=True, config=CFG)
        assert res.fee_inr == 0.0
        assert res.fee_coverage_ratio == 0.0
        assert res.net_settlement_inr == round(amt, 2)
''',
        "guided_rca": {
            "incident_title": "SEV-1: UPI Zero-MDR Divide-by-Zero Crash & Synchronous WAL Latency",
            "severity": "SEV-1",
            "root_causes": [
                "Crash Bug (`payment_engine.py`): Unguarded `cashback_inr / fee_inr` raises `ZeroDivisionError` on Zero-MDR UPI checkouts (`fee_inr == 0.0`).",
                "Latency SLO Regression (`config.yaml`): `batch_settlement_enabled: false` and `ledger_sync_delay_ms: 210` push P99 latency to ~260ms (> 150ms SLO).",
            ],
            "plain_fix_bullets": [
                "Added `if fee_inr > 0` safety guard in `payment_engine.py` so ₹0-fee UPI checkouts never divide by zero.",
                "Re-enabled `batch_settlement_enabled: true` and restored `ledger_sync_delay_ms: 12` in `config.yaml`.",
            ],
        },
        "attempt1_title": "Attempt #1: Add Zero-MDR Fee Guard in `payment_engine.py`",
    },
    "card_key_drift": {
        "id": "card_key_drift",
        "name": "Scenario 2: Card Config Key Drift + Retry Lag",
        "release": "v2.4.2-schema-drift",
        "short_story": "Release v2.4.2 looks up missing key `card_merchant_bps` (crashing Card payments) and introduces a 195ms retry lag.",
        "config_yaml": SCENARIO_2_CONFIG,
        "payment_engine_py": SCENARIO_2_ENGINE,
        "immunize_test_py": '''"""Auto-generated by SentinelSRE to guard against config.yaml MDR key schema drift."""

import pathlib
import yaml
from target_service.payment_engine import calculate_settlement

CFG = yaml.safe_load((pathlib.Path(__file__).resolve().parents[1] / "config.yaml").read_text(encoding="utf-8"))


def test_immunize_card_and_missing_config_keys_fallback() -> None:
    res = calculate_settlement("TXN-IMM-CARD", 1000.0, "CARD", promo_applied=False, config={"payment_rules": {}})
    assert res.fee_inr == 3.0
    assert res.net_settlement_inr == 997.0
''',
        "guided_rca": {
            "incident_title": "SEV-1: Card Fee Config Schema Drift (`KeyError`) & Retry Latency Spike",
            "severity": "SEV-1",
            "root_causes": [
                "Schema Drift Crash (`payment_engine.py`): Lookup `rules['card_merchant_bps']` raises `KeyError` because `config.yaml` defines `standard_mdr_bps`.",
                "Latency SLO Regression (`config.yaml`): Unbatched writes (`batch_settlement_enabled: false`) + `ledger_sync_delay_ms: 195` breach the 150ms P99 target.",
            ],
            "plain_fix_bullets": [
                "Restored safe `rules.get('standard_mdr_bps', 30)` key lookup in `payment_engine.py` for Card checkouts.",
                "Restored async batch settlement and `12ms` ledger sync in `config.yaml`.",
            ],
        },
        "attempt1_title": "Attempt #1: Fix `standard_mdr_bps` Config Key Lookup in `payment_engine.py`",
    },
    "cashback_overflow": {
        "id": "cashback_overflow",
        "name": "Scenario 3: Promo 150% Math Bug + Lock Contention",
        "release": "v2.4.3-promo-overflow",
        "short_story": "Release v2.4.3 forgets `/ 100` in cashback math (computing 150% cashback & aborting!) plus 205ms DB lock wait.",
        "config_yaml": SCENARIO_3_CONFIG,
        "payment_engine_py": SCENARIO_3_ENGINE,
        "immunize_test_py": '''"""Auto-generated by SentinelSRE to enforce promo cashback percentage bounds."""

import pathlib
import yaml
from target_service.payment_engine import calculate_settlement

CFG = yaml.safe_load((pathlib.Path(__file__).resolve().parents[1] / "config.yaml").read_text(encoding="utf-8"))


def test_immunize_promo_cashback_never_exceeds_principal() -> None:
    res = calculate_settlement("TXN-IMM-PROMO", 5000.0, "UPI", promo_applied=True, config=CFG)
    assert res.cashback_inr == 75.0
    assert res.cashback_inr < res.amount_inr
''',
        "guided_rca": {
            "incident_title": "SEV-1: Promo Cashback Percentage Multiplier Overflow & Sync Contention",
            "severity": "SEV-1",
            "root_causes": [
                "Financial Math Bug (`payment_engine.py`): Missing `/ 100.0` divisor multiplies amount by `1.5` instead of `1.5%`, raising `RuntimeError` on every promo payment.",
                "Latency SLO Regression (`config.yaml`): Synchronous lock delay (`ledger_sync_delay_ms: 205`) pushes P99 checkout speed above 250ms.",
            ],
            "plain_fix_bullets": [
                "Fixed percentage calculation to `amount_inr * (cashback_pct / 100.0)` in `payment_engine.py`.",
                "Re-enabled batch settlement and lowered `ledger_sync_delay_ms` from `205ms -> 12ms` in `config.yaml`.",
            ],
        },
        "attempt1_title": "Attempt #1: Fix Promo Cashback `/ 100.0` Percentage Formula in `payment_engine.py`",
    },
}


def list_scenarios() -> list[dict[str, str]]:
    return [
        {
            "id": sc["id"],
            "name": sc["name"],
            "release": sc["release"],
            "short_story": sc["short_story"],
        }
        for sc in CHAOS_SCENARIOS.values()
    ]


def write_clean_baseline(service_dir: pathlib.Path) -> None:
    (service_dir / "config.yaml").write_text(CLEAN_CONFIG_YAML, encoding="utf-8")
    (service_dir / "payment_engine.py").write_text(CLEAN_PAYMENT_ENGINE_PY, encoding="utf-8")
    auto_test = service_dir / "tests" / "test_auto_immunize.py"
    if auto_test.exists():
        auto_test.unlink()


def write_broken_chaos_release(
    service_dir: pathlib.Path, scenario_id: str = "upi_zero_mdr"
) -> dict[str, Any]:
    sc = CHAOS_SCENARIOS.get(scenario_id) or CHAOS_SCENARIOS["upi_zero_mdr"]
    (service_dir / "config.yaml").write_text(sc["config_yaml"], encoding="utf-8")
    (service_dir / "payment_engine.py").write_text(sc["payment_engine_py"], encoding="utf-8")
    auto_test = service_dir / "tests" / "test_auto_immunize.py"
    if auto_test.exists():
        auto_test.unlink()
    return sc
