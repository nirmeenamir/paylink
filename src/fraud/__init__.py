"""Public interface of the Fraud Checks module (ADR-003).

Payment imports from here: it builds the chain with ``build_fraud_chain`` and
calls ``chain.check(request)`` inside the payment transaction (ADR-002). Fraud
owns no tables; it reads limits, payment history and blocked status through the
public interfaces of Fees, Payment and Identity.
"""

from src.fraud.domain.blocked_account import BlockedAccountRule
from src.fraud.domain.chain import FraudChain
from src.fraud.domain.codes import FraudCode
from src.fraud.domain.daily_limit import DailyLimitRule
from src.fraud.domain.models import FraudRequest, FraudResult
from src.fraud.domain.ports import (
    AccountDirectory,
    LimitsProvider,
    PaymentHistory,
)
from src.fraud.domain.rule import FraudRule
from src.fraud.domain.velocity import VelocityRule
from src.fraud.factory import build_fraud_chain

__all__ = [
    "AccountDirectory",
    "BlockedAccountRule",
    "DailyLimitRule",
    "FraudChain",
    "FraudCode",
    "FraudRequest",
    "FraudResult",
    "FraudRule",
    "LimitsProvider",
    "PaymentHistory",
    "VelocityRule",
    "build_fraud_chain",
]
