from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import Protocol
from uuid import UUID

from src.notifications.models import NotificationChannel, NotificationStatus
from src.notifications.senders import ChannelSender, Recipient
from src.notifications.templates import render, template_for
from src.payment.events import PaymentEvent

logger = logging.getLogger("paylink.notifications.service")

Sleep = Callable[[float], Awaitable[None]]


class NotificationRepository(Protocol):
    def add_if_absent(
        self,
        *,
        event_id: UUID,
        user_id: UUID,
        payment_id: UUID,
        channel: NotificationChannel,
        template: str,
    ) -> UUID | None: ...

    def record_attempt(self, notification_id: UUID) -> None: ...

    def set_status(
        self,
        notification_id: UUID,
        status: NotificationStatus,
    ) -> None: ...


class NotificationService:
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
        for channel in (
            NotificationChannel.SMS,
            NotificationChannel.PUSH,
            NotificationChannel.EMAIL,
        ):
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

        template = template_for(event)
        message = render(template, event, channel)
        notification_id = self.repository.add_if_absent(
            event_id=event.event_id,
            user_id=event.customer_id,
            payment_id=event.payment_id,
            channel=channel,
            template=template,
        )
        if notification_id is None:
            return

        recipient = Recipient(
            user_id=event.customer_id,
            phone=event.customer_phone,
            email=event.customer_email,
        )
        for attempt in range(self.max_retries + 1):
            if attempt > 0:
                await self.sleep(
                    self.retry_delays[min(attempt - 1, len(self.retry_delays) - 1)]
                )
            self.repository.record_attempt(notification_id)
            try:
                await sender.send(recipient, message, event.reference)
            except Exception:
                continue
            self.repository.set_status(notification_id, NotificationStatus.SENT)
            return

        self.repository.set_status(notification_id, NotificationStatus.UNDELIVERED)
