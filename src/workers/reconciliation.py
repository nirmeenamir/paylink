from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import signal
from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from datetime import UTC, date, datetime, time, timedelta

import httpx2 as httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.biller_catalog.models import BillerModel
from src.biller_integration.config import get_biller_settings
from src.core.database import AsyncSessionLocal
from src.reconciliation.adapters.payment import (
    SqlPaymentDirectory,
    SqlPaymentResolver,
)
from src.reconciliation.repository import SqlReconciliationRepository
from src.reconciliation.service import ReconciliationService
from src.reconciliation.source import HttpSettlementSource, SettlementSource
from src.shared.broker.config import get_broker_settings
from src.shared.broker.connection import (
    connect_publisher_with_retry,
    connect_with_retry,
)
from src.shared.broker.consumer import MessageAction, consume_queue, decide_message
from src.shared.broker.publisher import RabbitMqEventPublisher
from src.shared.broker.serialization import DeserializationError
from src.shared.broker.topology import RECONCILIATION_QUEUE
from src.shared.events import EventPublisher

logger = logging.getLogger("paylink.workers.reconciliation")
SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
ReconciliationAction = Callable[[str, date], Awaitable[None]]


def parse_reconciliation_request(payload: bytes | str) -> tuple[str, date]:
    try:
        data = json.loads(payload)
    except (json.JSONDecodeError, UnicodeDecodeError, TypeError) as exc:
        raise DeserializationError("Reconciliation request is not valid JSON") from exc
    if not isinstance(data, dict) or set(data) != {"biller_code", "day"}:
        raise DeserializationError("Reconciliation request fields are invalid")
    biller_code = data["biller_code"]
    day_value = data["day"]
    if not isinstance(biller_code, str) or not biller_code:
        raise DeserializationError("biller_code must be a non-empty string")
    if not isinstance(day_value, str):
        raise DeserializationError("day must be a YYYY-MM-DD string")
    try:
        parsed_day = date.fromisoformat(day_value)
    except ValueError as exc:
        raise DeserializationError("day must be a YYYY-MM-DD string") from exc
    if parsed_day.isoformat() != day_value:
        raise DeserializationError("day must be a YYYY-MM-DD string")
    return biller_code, parsed_day


async def process_reconciliation_request(
    payload: bytes | str,
    session_factory: SessionFactory,
    source: SettlementSource,
    *,
    publisher: EventPublisher | None = None,
) -> None:
    biller_code, day = parse_reconciliation_request(payload)
    csv_text = await source.fetch(biller_code, day)
    async with session_factory() as session:
        try:
            service = ReconciliationService(
                directory=SqlPaymentDirectory(session),
                resolver=SqlPaymentResolver(session, publisher=publisher),
                repository=SqlReconciliationRepository(session),
            )
            await service.run(biller_code, day, csv_text)
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def handle_reconciliation_message(
    body: bytes,
    session_factory: SessionFactory,
    source: SettlementSource,
    *,
    action: ReconciliationAction | None = None,
    publisher: EventPublisher | None = None,
) -> None:
    biller_code, day = parse_reconciliation_request(body)
    logger.info("Processing reconciliation request type=reconciliation.requested")
    if action is None:
        await process_reconciliation_request(
            body,
            session_factory,
            source,
            publisher=publisher,
        )
    else:
        await action(biller_code, day)


async def reconciliation_message_action(
    body: bytes,
    session_factory: SessionFactory,
    source: SettlementSource,
    *,
    action: ReconciliationAction | None = None,
    publisher: EventPublisher | None = None,
) -> MessageAction:
    async def handler(payload: bytes) -> None:
        await handle_reconciliation_message(
            payload,
            session_factory,
            source,
            action=action,
            publisher=publisher,
        )

    return await decide_message(body, handler)


async def active_biller_codes(session_factory: SessionFactory) -> list[str]:
    async with session_factory() as session:
        result = await session.scalars(
            select(BillerModel.code)
            .where(BillerModel.is_active.is_(True))
            .order_by(BillerModel.code)
        )
        return list(result.all())


def previous_utc_day(now: datetime) -> date:
    if now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    return now.astimezone(UTC).date() - timedelta(days=1)


def reconciliation_requests(
    biller_codes: Sequence[str],
    day: date,
) -> list[dict[str, str]]:
    return [{"biller_code": code, "day": day.isoformat()} for code in biller_codes]


async def publish_reconciliation_requests(
    publisher: RabbitMqEventPublisher,
    biller_codes: Sequence[str],
    day: date,
) -> None:
    for request in reconciliation_requests(biller_codes, day):
        await publisher.publish_json(
            "reconciliation.requested",
            request,
            message_id=f"{request['biller_code']}:{request['day']}",
        )


def _parse_run_at(value: str | None = None) -> time:
    raw = value if value is not None else os.getenv("RECONCILIATION_RUN_AT", "00:30")
    try:
        parsed = datetime.strptime(raw, "%H:%M").time()
    except ValueError as exc:
        raise ValueError("RECONCILIATION_RUN_AT must be HH:MM in UTC") from exc
    if parsed.strftime("%H:%M") != raw:
        raise ValueError("RECONCILIATION_RUN_AT must be HH:MM in UTC")
    return parsed


async def _daily_scheduler(
    publisher: RabbitMqEventPublisher,
    stop: asyncio.Event,
    *,
    session_factory: SessionFactory,
    run_at: time,
) -> None:
    while not stop.is_set():
        now = datetime.now(UTC)
        next_run = datetime.combine(now.date(), run_at, tzinfo=UTC)
        if next_run <= now:
            next_run += timedelta(days=1)
        try:
            await asyncio.wait_for(stop.wait(), timeout=(next_run - now).total_seconds())
            return
        except TimeoutError:
            pass
        codes = await active_biller_codes(session_factory)
        await publish_reconciliation_requests(publisher, codes, previous_utc_day(datetime.now(UTC)))


def _install_shutdown_signals(stop: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()
    for stop_signal in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(stop_signal, stop.set)
        except NotImplementedError:
            signal.signal(stop_signal, lambda *_: loop.call_soon_threadsafe(stop.set))


async def run_worker() -> None:
    stop = asyncio.Event()
    _install_shutdown_signals(stop)
    settings = get_broker_settings()
    connection, channel = await connect_with_retry(settings.rabbitmq_url)
    publisher = await connect_publisher_with_retry(settings.rabbitmq_url)
    source_client = httpx.AsyncClient()
    source = HttpSettlementSource(get_biller_settings(), source_client)

    async def request_handler(body: bytes) -> None:
        await handle_reconciliation_message(
            body,
            AsyncSessionLocal,
            source,
            publisher=publisher,
        )

    consumer = asyncio.create_task(
        consume_queue(
            channel,
            RECONCILIATION_QUEUE,
            request_handler,
            prefetch_count=settings.rabbitmq_prefetch_count,
        )
    )
    scheduler = asyncio.create_task(
        _daily_scheduler(
            publisher,
            stop,
            session_factory=AsyncSessionLocal,
            run_at=_parse_run_at(),
        )
    )
    try:
        await stop.wait()
    finally:
        consumer.cancel()
        scheduler.cancel()
        await asyncio.gather(consumer, scheduler, return_exceptions=True)
        await source_client.aclose()
        await publisher.close()
        await channel.close()
        await connection.close()


async def _run_now(day: date | None) -> None:
    target_day = day or previous_utc_day(datetime.now(UTC))
    codes = await active_biller_codes(AsyncSessionLocal)
    publisher = await connect_publisher_with_retry(get_broker_settings().rabbitmq_url)
    try:
        await publish_reconciliation_requests(publisher, codes, target_day)
    finally:
        await publisher.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-now", action="store_true")
    parser.add_argument("--day", type=date.fromisoformat)
    args = parser.parse_args()
    if args.day is not None and not args.run_now:
        parser.error("--day requires --run-now")
    if args.run_now:
        asyncio.run(_run_now(args.day))
    else:
        asyncio.run(run_worker())


if __name__ == "__main__":
    main()
