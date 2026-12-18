from enum import StrEnum


class PaymentStatus(StrEnum):
    INITIATED = "INITIATED"
    FUNDS_HELD = "FUNDS_HELD"
    SENT_TO_BILLER = "SENT_TO_BILLER"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"
    REJECTED = "REJECTED"
    REFUNDED = "REFUNDED"


class RefundRequestStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


__all__ = ["PaymentStatus", "RefundRequestStatus"]
