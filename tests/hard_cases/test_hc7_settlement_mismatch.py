"""HC7: The nightly settlement file lists a payment PayLink has as Failed.

Required outcome: the difference is flagged in the reconciliation report for support to review;
the payment state is not changed. Code owner: Nirmeen (reconciliation).
"""

import asyncio
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import httpx2 as httpx
import pytest

from mocks.electroco.app import create_app
from src.reconciliation.domain import (
    STATE_COMPLETED,
    STATE_FAILED,
    STATE_UNKNOWN,
    STATUS_MISMATCH,
    PaymentSnapshot,
)
from src.reconciliation.service import ReconciliationService
from tests.fakes.reconciliation import (
    InMemoryPaymentDirectory,
    InMemoryReconciliationRepository,
    RecordingResolver,
)

pytestmark = [pytest.mark.hard_case, pytest.mark.integration]

BASE_URL = "http://electroco-mock:9001"


def test_hc7_settlement_lists_failed_payment_is_flagged_not_changed() -> None:
    async def scenario() -> None:
        app = create_app(sleep=_async_noop)
        payment_id = uuid4()
        payment = PaymentSnapshot(
            payment_id=payment_id,
            reference="PL-20261210-000200",
            biller_code="ELECTROCO",
            biller_transaction_id=None,
            amount=Decimal("350.00"),
            state=STATE_FAILED,
        )
        directory = InMemoryPaymentDirectory([payment])
        resolver = RecordingResolver()
        repository = InMemoryReconciliationRepository()
        service = ReconciliationService(directory, resolver, repository)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=BASE_URL,
        ) as client:
            tamper_response = await client.post(
                "/_control/settlement/tamper",
                json={
                    "date": "2026-12-10",
                    "add": [
                        {
                            "biller_transaction_id": "EC-TX-999999",
                            "reference": "PL-20261210-000200",
                            "amount": "350.00",
                        }
                    ],
                },
            )
            assert tamper_response.status_code == 200
            settlement_response = await client.get(
                "/_control/settlement",
                params={"date": "2026-12-10"},
            )
            assert settlement_response.status_code == 200

        report = await service.run(
            "ELECTROCO",
            date(2026, 12, 10),
            settlement_response.text,
        )

        assert len(report.differences) == 1
        assert report.differences[0].difference_type == STATUS_MISMATCH
        assert report.differences[0].payment_id == payment_id
        assert report.differences[0].biller_transaction_id == "EC-TX-999999"
        assert report.matched_count == 0
        assert resolver.confirm_calls == []
        assert resolver.fail_calls == []
        assert directory.payments[0].state == STATE_FAILED
        assert len(repository.reports) == 1

    asyncio.run(scenario())


def test_hc7_report_is_repeatable() -> None:
    async def scenario() -> None:
        app = create_app(sleep=_async_noop)
        payment = PaymentSnapshot(
            payment_id=uuid4(),
            reference="PL-20261210-000200",
            biller_code="ELECTROCO",
            biller_transaction_id=None,
            amount=Decimal("350.00"),
            state=STATE_FAILED,
        )
        resolver = RecordingResolver()
        repository = InMemoryReconciliationRepository()
        service = ReconciliationService(
            InMemoryPaymentDirectory([payment]),
            resolver,
            repository,
        )

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=BASE_URL,
        ) as client:
            tamper_response = await client.post(
                "/_control/settlement/tamper",
                json={
                    "date": "2026-12-10",
                    "add": [
                        {
                            "biller_transaction_id": "EC-TX-999999",
                            "reference": "PL-20261210-000200",
                            "amount": "350.00",
                        }
                    ],
                },
            )
            assert tamper_response.status_code == 200
            settlement_response = await client.get(
                "/_control/settlement",
                params={"date": "2026-12-10"},
            )
            assert settlement_response.status_code == 200
            first_csv = settlement_response.text
            repeated_settlement_response = await client.get(
                "/_control/settlement",
                params={"date": "2026-12-10"},
            )
            assert repeated_settlement_response.status_code == 200
            csv_text = repeated_settlement_response.text
            assert csv_text == first_csv

        first = await service.run("ELECTROCO", date(2026, 12, 10), csv_text)
        second = await service.run("ELECTROCO", date(2026, 12, 10), csv_text)

        assert first.differences == second.differences
        assert first.matched_count == second.matched_count == 0
        assert resolver.confirm_calls == []
        assert resolver.fail_calls == []
        assert len(repository.reports) == 2

    asyncio.run(scenario())


def test_hc7_mock_payment_listed_and_matched() -> None:
    async def scenario() -> None:
        app = create_app(sleep=_async_noop)
        settlement_day = datetime.now(UTC).date()
        reference = "PL-20261210-000201"
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=BASE_URL,
        ) as client:
            payment_response = await client.post(
                "/api/v1/payments",
                json={
                    "reference": reference,
                    "meter_number": "10000001",
                    "amount": "350.00",
                },
            )
            assert payment_response.status_code == 200
            transaction_id = payment_response.json()["biller_transaction_id"]
            settlement_response = await client.get(
                "/_control/settlement",
                params={"date": settlement_day.isoformat()},
            )
            assert settlement_response.status_code == 200

        payment = PaymentSnapshot(
            payment_id=uuid4(),
            reference=reference,
            biller_code="ELECTROCO",
            biller_transaction_id=transaction_id,
            amount=Decimal("350.00"),
            state=STATE_COMPLETED,
        )
        resolver = RecordingResolver()
        repository = InMemoryReconciliationRepository()
        service = ReconciliationService(
            InMemoryPaymentDirectory([payment]),
            resolver,
            repository,
        )
        report = await service.run(
            "ELECTROCO",
            settlement_day,
            settlement_response.text,
        )

        assert report.matched_count == 1
        assert report.differences == ()
        assert resolver.confirm_calls == []

    asyncio.run(scenario())


def test_hc7_unknown_payment_resolved_from_settlement() -> None:
    async def scenario() -> None:
        app = create_app(sleep=_async_noop)
        settlement_day = datetime.now(UTC).date()
        reference = "PL-20261210-000202"
        payment_id = uuid4()
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=BASE_URL,
        ) as client:
            behavior_response = await client.post(
                "/_control/behavior",
                json={
                    "mode": "drop_response",
                    "recorded_result": "paid",
                    "hang_seconds": 0.001,
                },
            )
            assert behavior_response.status_code == 200
            payment_response = await client.post(
                "/api/v1/payments",
                json={
                    "reference": reference,
                    "meter_number": "10000001",
                    "amount": "350.00",
                },
            )
            assert payment_response.status_code == 504
            status_response = await client.get(f"/api/v1/payments/{reference}")
            assert status_response.status_code == 200
            transaction_id = status_response.json()["biller_transaction_id"]
            settlement_response = await client.get(
                "/_control/settlement",
                params={"date": settlement_day.isoformat()},
            )
            assert settlement_response.status_code == 200

        payment = PaymentSnapshot(
            payment_id=payment_id,
            reference=reference,
            biller_code="ELECTROCO",
            biller_transaction_id=None,
            amount=Decimal("350.00"),
            state=STATE_UNKNOWN,
        )
        resolver = RecordingResolver()
        repository = InMemoryReconciliationRepository()
        service = ReconciliationService(
            InMemoryPaymentDirectory([payment]),
            resolver,
            repository,
        )
        report = await service.run(
            "ELECTROCO",
            settlement_day,
            settlement_response.text,
        )

        assert resolver.confirm_calls == [(payment_id, transaction_id)]
        assert report.matched_count == 1
        assert report.differences == ()

    asyncio.run(scenario())


async def _async_noop(seconds: float) -> None:
    return None
