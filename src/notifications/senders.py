from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

import httpx2 as httpx

from src.notifications.config import SenderSettings
from src.notifications.models import NotificationChannel
from src.notifications.templates import RenderedMessage

logger = logging.getLogger("paylink.notifications.senders")


class DeliveryError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Recipient:
    user_id: UUID
    phone: str
    email: str | None


class ChannelSender(Protocol):
    channel: NotificationChannel

    async def send(
        self,
        recipient: Recipient,
        message: RenderedMessage,
        reference: str,
    ) -> None: ...


class SmsSender:
    channel = NotificationChannel.SMS

    def __init__(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        timeout: float = 5.0,
    ) -> None:
        self.client = client
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def send(
        self,
        recipient: Recipient,
        message: RenderedMessage,
        reference: str,
    ) -> None:
        try:
            response = await self.client.post(
                f"{self.base_url}/sms/send",
                json={
                    "to": recipient.phone,
                    "message": message.body,
                    "reference": reference,
                },
                timeout=self.timeout,
            )
        except httpx.TimeoutException:
            self._raise_delivery_error(reference, "request timed out")
        except httpx.TransportError:
            self._raise_delivery_error(reference, "transport error")

        if response.status_code != 200:
            self._raise_delivery_error(reference, f"HTTP {response.status_code}")

        try:
            body = response.json()
        except ValueError:
            self._raise_delivery_error(reference, "invalid JSON response")

        if not isinstance(body, dict) or body.get("status") != "SENT":
            self._raise_delivery_error(reference, "provider status was not SENT")

    @staticmethod
    def _raise_delivery_error(reference: str, reason: str) -> None:
        logger.warning("SMS delivery failed for reference %s: %s", reference, reason)
        raise DeliveryError(reason)


class PushSender:
    channel = NotificationChannel.PUSH

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    async def send(
        self,
        recipient: Recipient,
        message: RenderedMessage,
        reference: str,
    ) -> None:
        logger.info("Notification delivery reference=%s channel=%s", reference, self.channel.value)
        if self.fail:
            raise DeliveryError("simulated failure")


class EmailSender:
    channel = NotificationChannel.EMAIL

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    async def send(
        self,
        recipient: Recipient,
        message: RenderedMessage,
        reference: str,
    ) -> None:
        logger.info("Notification delivery reference=%s channel=%s", reference, self.channel.value)
        if recipient.email is None or recipient.email == "":
            raise DeliveryError("no email address")
        if self.fail:
            raise DeliveryError("simulated failure")


def build_senders(
    client: httpx.AsyncClient,
    settings: SenderSettings,
) -> dict[NotificationChannel, ChannelSender]:
    return {
        NotificationChannel.SMS: SmsSender(
            client,
            settings.sms_base_url,
            timeout=settings.sms_timeout_seconds,
        ),
        NotificationChannel.PUSH: PushSender(),
        NotificationChannel.EMAIL: EmailSender(),
    }
