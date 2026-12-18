from __future__ import annotations

import asyncio
import time
from uuid import uuid4

import httpx2 as httpx
import pytest
from fastapi import FastAPI

from mocks.aquaco.app import create_app as create_aquaco_app
from mocks.electroco.app import create_app as create_electroco_app
from mocks.sms.app import create_app as create_sms_app
from mocks.topupnet.app import create_app as create_topupnet_app
from src.biller_integration.aquaco import AquaCoAdapter
from src.biller_integration.electroco import ElectroCoAdapter
from src.biller_integration.topupnet import TopUpNetAdapter
from src.notifications.models import NotificationChannel, NotificationStatus
from src.notifications.senders import EmailSender, PushSender, SmsSender
from src.notifications.service import NotificationService
from src.payment.events import PaymentCompleted
from src.payment.ports.biller import (
    BillerOutcome,
    BillerPaymentRequest,
    BillerResult,
)
from src.shared.money import Money
from tests.fakes.notifications import FakeSleep, InMemoryNotificationRepository

pytestmark = pytest.mark.integration

_TOPUPNET_TEST_PHONE = "01000000000"
_SLOW_AQUACO_SECONDS = 0.5


async def _no_sleep(_: float) -> None:
    return None


async def _set_behavior(
    app: FastAPI,
    base_url: str,
    behavior: dict[str, object],
) -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url=base_url,
    ) as client:
        response = await client.post("/_control/behavior", json=behavior)
    assert response.status_code == 200


def _request(biller: str, index: int) -> BillerPaymentRequest:
    reference = f"PL-NFR3-{biller}-{index}-{uuid4().hex}"
    if biller == "ELECTROCO":
        return BillerPaymentRequest(
            reference=reference,
            fields={"meter_number": "10000001"},
            bill_reference=None,
            amount=Money("350.00"),
        )
    if biller == "AQUACO":
        return BillerPaymentRequest(
            reference=reference,
            fields={"subscriber_code": "20000001"},
            bill_reference="AQ-BILL-0001",
            amount=Money("120.50"),
        )
    return BillerPaymentRequest(
        reference=reference,
        fields={"phone_number": _TOPUPNET_TEST_PHONE},
        bill_reference=None,
        amount=Money("50.00"),
    )


def _adapters(
    electroco_app: FastAPI,
    aquaco_app: FastAPI,
    topupnet_app: FastAPI,
    *,
    aqua_timeout: float = 2.0,
) -> dict[str, ElectroCoAdapter | AquaCoAdapter | TopUpNetAdapter]:
    return {
        "ELECTROCO": ElectroCoAdapter(
            "http://electroco.test",
            timeout=2.0,
            transport=httpx.ASGITransport(app=electroco_app),
        ),
        "AQUACO": AquaCoAdapter(
            "http://aquaco.test",
            timeout=aqua_timeout,
            transport=httpx.ASGITransport(app=aquaco_app),
        ),
        "TOPUPNET": TopUpNetAdapter(
            "http://topupnet.test",
            callback_url="http://paylink.test/callbacks/topupnet",
            timeout=2.0,
            transport=httpx.ASGITransport(app=topupnet_app),
        ),
    }


@pytest.mark.parametrize("down_biller", ["AQUACO", "ELECTROCO"])
def test_healthy_billers_complete_while_one_biller_is_unavailable(down_biller: str):
    """Send 30 requests to each healthy biller (60 total) beside one unavailable call.

    The slow AquaCo case uses an in-process 0.5-second dropped response, not the
    payment service's configured 10-second timeout. Without payment orchestration,
    the adapter reports TIMEOUT rather than a persisted UNKNOWN payment.
    """

    async def scenario() -> None:
        slow_aqua_started = asyncio.Event()

        async def aqua_sleep(seconds: float) -> None:
            slow_aqua_started.set()
            await asyncio.sleep(seconds)

        electroco_app = create_electroco_app()
        aquaco_app = create_aquaco_app(sleep=aqua_sleep, fast=True)
        topupnet_app = create_topupnet_app(sleep=_no_sleep)
        adapters = _adapters(electroco_app, aquaco_app, topupnet_app)

        await _set_behavior(
            topupnet_app,
            "http://topupnet.test",
            {
                "mode": "normal",
                "callback_result": "none",
                "callback_delay_seconds": 0,
            },
        )

        if down_biller == "AQUACO":
            await _set_behavior(
                aquaco_app,
                "http://aquaco.test",
                {
                    "mode": "drop_response",
                    "hang_seconds": _SLOW_AQUACO_SECONDS,
                    "recorded_result": "paid",
                },
            )
            slow_request = asyncio.create_task(
                adapters["AQUACO"].send_payment(_request("AQUACO", 0))
            )
            await asyncio.wait_for(slow_aqua_started.wait(), timeout=1)
            unavailable_request = slow_request
            healthy_billers = ("ELECTROCO", "TOPUPNET")
        else:
            await _set_behavior(
                electroco_app,
                "http://electroco.test",
                {"mode": "down"},
            )
            unavailable_request = asyncio.create_task(
                adapters["ELECTROCO"].send_payment(_request("ELECTROCO", 0))
            )
            healthy_billers = ("AQUACO", "TOPUPNET")

        healthy_started = time.monotonic()
        healthy_results: list[BillerResult] = await asyncio.gather(
            *(
                adapters[biller].send_payment(_request(biller, index))
                for biller in healthy_billers
                for index in range(30)
            )
        )
        healthy_elapsed = time.monotonic() - healthy_started
        unavailable_result = await unavailable_request

        assert len(healthy_results) == 60
        assert all(
            result.outcome
            in {
                BillerOutcome.CONFIRMED,
                BillerOutcome.PENDING,
            }
            for result in healthy_results
        )
        assert unavailable_result.outcome is BillerOutcome.TIMEOUT
        if down_biller == "AQUACO":
            assert healthy_elapsed < _SLOW_AQUACO_SECONDS

    asyncio.run(scenario())


def test_sms_outage_does_not_raise_from_handle_and_marks_notification_undelivered():
    async def scenario() -> None:
        sms_app = create_sms_app(sleep=_no_sleep)
        sms_transport = httpx.ASGITransport(app=sms_app)
        await _set_behavior(sms_app, "http://sms.test", {"mode": "down"})

        async with httpx.AsyncClient(transport=sms_transport) as client:
            repository = InMemoryNotificationRepository()
            service = NotificationService(
                repository=repository,
                senders={
                    NotificationChannel.SMS: SmsSender(client, "http://sms.test"),
                    NotificationChannel.PUSH: PushSender(),
                    NotificationChannel.EMAIL: EmailSender(),
                },
                sleep=FakeSleep(),
            )
            event = PaymentCompleted(
                payment_id=uuid4(),
                reference="PL-NFR3-SMS",
                customer_id=uuid4(),
                customer_phone="REDACTED",
                customer_email=None,
                biller_code="ELECTROCO",
                amount=Money("1.00"),
                fee_amount=Money("0.00"),
                total=Money("1.00"),
            )

            await service.handle(event)

        sms_row = repository.row_for(NotificationChannel.SMS)
        assert sms_row is not None
        assert sms_row.status is NotificationStatus.UNDELIVERED
        assert sms_row.attempts == 4

    asyncio.run(scenario())
