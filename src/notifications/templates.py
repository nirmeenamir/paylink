from __future__ import annotations

from dataclasses import dataclass

from src.notifications.models import NotificationChannel
from src.payment.events import (
    PaymentCompleted,
    PaymentEvent,
    PaymentFailed,
    PaymentRefunded,
    PaymentUnknown,
)
from src.shared.money import Money

PAYMENT_COMPLETED = "payment_completed"
PAYMENT_FAILED = "payment_failed"
PAYMENT_UNKNOWN = "payment_unknown"
PAYMENT_REFUNDED = "payment_refunded"


@dataclass(frozen=True, slots=True)
class RenderedMessage:
    subject: str
    body: str


def template_for(event: PaymentEvent) -> str:
    if isinstance(event, PaymentCompleted):
        return PAYMENT_COMPLETED
    if isinstance(event, PaymentFailed):
        return PAYMENT_FAILED
    if isinstance(event, PaymentUnknown):
        return PAYMENT_UNKNOWN
    if isinstance(event, PaymentRefunded):
        return PAYMENT_REFUNDED
    raise ValueError(f"Unsupported payment event: {type(event).__name__}")


def _money(value: Money) -> str:
    return f"{value.to_decimal():.2f} EGP"


def _total(event: PaymentEvent) -> Money:
    if isinstance(event, (PaymentCompleted, PaymentFailed, PaymentUnknown, PaymentRefunded)):
        return event.total
    raise ValueError(f"Unsupported payment event: {type(event).__name__}")


def _sentence(event: PaymentEvent) -> str:
    if isinstance(event, PaymentCompleted):
        return f"PayLink: payment {event.reference} to {event.biller_code} completed."
    if isinstance(event, PaymentFailed):
        return (
            f"PayLink: payment {event.reference} to {event.biller_code} failed: "
            f"{event.failure_reason} Your money was returned to your wallet."
        )
    if isinstance(event, PaymentUnknown):
        return (
            f"PayLink: payment {event.reference} to {event.biller_code} is being processed. "
            "We will notify you when it is confirmed."
        )
    if isinstance(event, PaymentRefunded):
        return (
            f"PayLink: payment {event.reference} to {event.biller_code} was refunded to your "
            "wallet."
        )
    raise ValueError(f"Unsupported payment event: {type(event).__name__}")


def _sms_body(event: PaymentEvent) -> str:
    total = _money(_total(event))
    if isinstance(event, PaymentFailed):
        prefix = f"PayLink: payment {event.reference} to {event.biller_code} failed: "
        suffix = f" Your money was returned to your wallet. Total: {total}."
        body = f"{prefix}{event.failure_reason}{suffix}"
        if len(body) > 160:
            reason_length = max(0, 160 - len(prefix) - len(suffix) - 3)
            body = f"{prefix}{event.failure_reason[:reason_length]}...{suffix}"
        return body
    return f"{_sentence(event)} Total: {total}."


def render(
    template: str,
    event: PaymentEvent,
    channel: NotificationChannel,
) -> RenderedMessage:
    expected_template = template_for(event)
    if template != expected_template:
        raise ValueError(
            f"Template {template!r} does not match event {type(event).__name__}"
        )

    if channel is NotificationChannel.SMS:
        return RenderedMessage(subject="", body=_sms_body(event))

    subject = {
        PAYMENT_COMPLETED: "Payment completed",
        PAYMENT_FAILED: "Payment failed",
        PAYMENT_UNKNOWN: "Payment is being processed",
        PAYMENT_REFUNDED: "Payment refunded",
    }[template]
    body = "\n".join(
        (
            _sentence(event),
            f"Amount: {_money(event.amount)}",
            f"Fee: {_money(event.fee_amount)}",
            f"Total: {_money(_total(event))}",
        )
    )
    return RenderedMessage(subject=subject, body=body)
