from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

import uvicorn
from fastapi import FastAPI, HTTPException, Response

from src.payment.events import PaymentCompleted
from src.shared.broker.publisher import RabbitMqEventPublisher
from src.shared.money import Money

_publisher: RabbitMqEventPublisher | None = None


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    global _publisher
    _publisher = await RabbitMqEventPublisher.connect(
        os.getenv("RABBITMQ_URL", "amqp://paylink:paylink@rabbitmq:5672/")
    )
    try:
        yield
    finally:
        await _publisher.close()
        _publisher = None


app = FastAPI(lifespan=lifespan)


@app.get("/health")
async def health() -> dict[str, bool]:
    if _publisher is None:
        raise HTTPException(status_code=503, detail="Publisher is not connected")
    return {"ready": True}


@app.post("/publish", status_code=204)
async def publish_payment_completed() -> Response:
    if _publisher is None:
        raise HTTPException(status_code=503, detail="Publisher is not connected")
    await _publisher.publish(
        PaymentCompleted(
            payment_id=uuid4(),
            reference=f"PL-LOAD-{uuid4().hex}",
            customer_id=uuid4(),
            customer_phone="REDACTED",
            customer_email="load@example.invalid",
            biller_code="ELECTROCO",
            amount=Money("1.00"),
            fee_amount=Money("0.00"),
            total=Money("1.00"),
        )
    )
    return Response(status_code=204)


if __name__ == "__main__":
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=int(os.getenv("EVENT_PUBLISHER_PORT", "8765")),
        log_level="error",
        access_log=False,
    )
