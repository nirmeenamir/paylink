"""build_fraud_chain: the three fraud rules wired to the real modules.

Fraud owns no tables (ADR-003). The chain reads limits from Fees (through
``build_fee_service``), payment history from Payment, blocked status from
Identity and the rule settings from the business configuration.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from src.core.clock import Clock, SystemClock
from src.core.config import get_business_config
from src.fees.factory import build_fee_service
from src.fraud.adapters.identity import IdentityAccountDirectory
from src.fraud.adapters.payment import SqlPaymentHistory
from src.fraud.domain.blocked_account import BlockedAccountRule
from src.fraud.domain.chain import FraudChain
from src.fraud.domain.daily_limit import DailyLimitRule
from src.fraud.domain.velocity import VelocityRule


def build_fraud_chain(db: AsyncSession, clock: Clock | None = None) -> FraudChain:
    """The daily-limit, velocity and blocked-account rules, in that order."""
    clock = clock or SystemClock()
    settings = get_business_config().fraud
    history = SqlPaymentHistory(db)
    accounts = IdentityAccountDirectory(db, clock)
    limits = build_fee_service(db)
    return FraudChain(
        [
            DailyLimitRule(history=history, limits=limits, clock=clock),
            VelocityRule(
                history=history,
                accounts=accounts,
                clock=clock,
                max_payments=settings.velocity_max_payments,
                window_seconds=settings.velocity_window_seconds,
                block_minutes=settings.velocity_block_minutes,
            ),
            BlockedAccountRule(accounts=accounts, clock=clock),
        ]
    )


__all__ = ["build_fraud_chain"]
