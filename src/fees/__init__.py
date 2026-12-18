"""Public interface of the Fees module (ADR-003).

Other modules import from here: Payment asks for fees and quotes, Fraud reads the
daily limit, and the admin service changes the stored settings. Nothing outside
the module reaches into ``domain/`` or the tables directly.
"""

from src.fees.domain.admin import FeeAdminService
from src.fees.domain.commission import CommissionService, calculate_commission
from src.fees.domain.config import FeeRuleConfig, LimitConfig
from src.fees.domain.fee_rule import FeeRule
from src.fees.domain.service import FeeQuote, FeeService
from src.fees.factory import build_commission_service, build_fee_service

__all__ = [
    "CommissionService",
    "FeeAdminService",
    "FeeQuote",
    "FeeRule",
    "FeeRuleConfig",
    "FeeService",
    "LimitConfig",
    "build_commission_service",
    "build_fee_service",
    "calculate_commission",
]
