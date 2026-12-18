from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping
from inspect import isawaitable
from typing import Protocol, TypeVar
from uuid import UUID

from src.notifications.models import NotificationChannel, NotificationStatus
from src.notifications.senders import ChannelSender, Recipient
from src.notifications.templates import RenderedMessage, render, template_for
from src.payment.events import PaymentEvent

logger = logging.getLogger("paylink.notifications.service")

Sleep = Callable[[float], Awaitable[None]]
T = TypeVar("T")
DELIVERY_ORDER = (
    NotificationChannel.SMS,
    NotificationChannel.PUSH,
    NotificationChannel.EMAIL,
)


class NotificationRepository(Protocol):
    async def add_if_absent(
        self,
        *,
        event_id: UUID,
        user_id: UUID,
        payment_id: UUID,
        channel: NotificationChannel,
        template: str,
    ) -> UUID | None: ...

    async def record_attempt(self, notification_id: UUID) -> None: ...

    async def set_status(
        self,
        notification_id: UUID,
        status: NotificationStatus,
    ) -> None: ...


async def _await_if_needed(value: T | Awaitable[T]) -> T:
    if isawaitable(value):
        return await value
    return value


class NotificationService:
    """Stores one record per (event_id, channel); makes 1 + max_retries attempts,
    never raises from handle, and marks failures UNDELIVERED after the last attempt.
    """

    def __init__(
        self,
        repository: NotificationRepository,
        senders: Mapping[NotificationChannel, ChannelSender],
        sleep: Sleep,
        max_retries: int = 3,
        retry_delays: tuple[float, ...] = (1.0, 2.0, 4.0),
    ) -> None:
        self.repository = repository
        self.senders = senders
        self.sleep = sleep
        self.max_retries = max_retries
        self.retry_delays = retry_delays

    async def handle(self, event: PaymentEvent) -> None:
        for channel in DELIVERY_ORDER:
            try:
                await self._deliver(event, channel)
            except Exception:
                logger.exception(
                    "Notification delivery failed for reference=%s channel=%s",
                    event.reference,
                    channel.value,
                )

    async def _deliver(
        self,
        event: PaymentEvent,
        channel: NotificationChannel,
    ) -> None:
        sender = self.senders.get(channel)
        if sender is None:
            return
        if channel is NotificationChannel.SMS and (
            event.customer_phone is None or not event.customer_phone.strip()
        ):
            return
        if channel is NotificationChannel.EMAIL and (
            event.customer_email is None or not event.customer_email.strip()
        ):
            return

        template = template_for(event)
        message = render(template, event, channel)
        notification_id = await _await_if_needed(
            self.repository.add_if_absent(
                event_id=event.event_id,
                user_id=event.customer_id,
                payment_id=event.payment_id,
                channel=channel,
                template=template,
            )
        )
        if notification_id is None:
            return

        recipient = Recipient(
            user_id=event.customer_id,
            phone=event.customer_phone,
            email=event.customer_email,
        )
        if not await self._send_with_retries(
            sender,
            recipient,
            message,
            event.reference,
            notification_id,
        ):
            await _await_if_needed(
                self.repository.set_status(
                    notification_id,
                    NotificationStatus.UNDELIVERED,
                )
            )

    async def _send_with_retries(
        self,
        sender: ChannelSender,
        recipient: Recipient,
        message: RenderedMessage,
        reference: str,
        notification_id: UUID,
    ) -> bool:
        for attempt in range(self.max_retries + 1):
            if attempt > 0:
                await self.sleep(self._delay_before_retry(attempt))
            await _await_if_needed(self.repository.record_attempt(notification_id))
            try:
                await sender.send(recipient, message, reference)
            except Exception:
                continue
            await _await_if_needed(
                self.repository.set_status(notification_id, NotificationStatus.SENT)
            )
            return True

        return False

    def _delay_before_retry(self, retry_number: int) -> float:
        return self.retry_delays[min(retry_number - 1, len(self.retry_delays) - 1)]
