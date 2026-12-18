# Pattern: Observer — payment-result notifications

**Module:** Notifications (`src/notifications/`)
**Owner:** Nirmeen

## Problem

`PaymentService` must not call SMS, email and push providers directly. Doing so couples
the money path to three delivery channels and makes provider failures part of payment
processing. HC5 requires a payment to remain completed when SMS is unavailable.
ADR-002 places notification work after the payment result is committed and assigns it to
a separate consumer.

## Code before

The sequence diagram is the repository's design evidence for the earlier direct-call
shape; no earlier executable Payment-to-provider implementation is present. The lines
below are illustrative, derived from `docs/design/sequence-payment.puml`, and were
never merged as application code:

```text
PaymentService -> NotificationService : notify customer (success template: reference, total)
NotificationService -> SmsProvider : send SMS (receipt)
NotificationService -> NotificationService : SMS status = UNDELIVERED (payment stays Completed)
```

The current ADR decision is to publish payment events after commit and let a separate
Notifications worker handle delivery. Payment initiation and biller-result processing
now use the shared publisher; the app's dependency provides the RabbitMQ publisher.

## AI refactoring prompt and answer

### AI prompt (summary; replace with the verbatim prompt if available)
Role: senior Python engineer. Context: PayLink modular monolith; Payment must publish PaymentCompleted, PaymentFailed and PaymentUnknown after commit; Notifications and Reconciliation consume them through RabbitMQ (ADR-002). Constraints: durable topic exchange paylink.events, dead-letter exchange paylink.events.dlx with queue paylink.dead_letter, queues notifications.payment_events (payment.*) and reconciliation.requests, manual ack, idempotent consumers, no business numbers in code (NFR-7). Output: publisher, consumer helper, two workers, compose services, tests first.

### AI answer (summary)
Copilot produced the topology, a publisher/serializer for the three payment events, a consumer helper with manual ack and reject-to-dead-letter for malformed messages, two worker entry points, compose services and tests.

### Critique of the AI answer
1. The consumer prefetch count was a hard-coded literal; our NFR-7 scanner flagged it. We made it configurable (RABBITMQ_PREFETCH_COUNT in BrokerSettings).
2. Compose interpolation picked up RABBITMQ_URL from the host shell, so the workers tried localhost:5672 inside Docker. The URL is now built from RABBITMQ_DEFAULT_USER/PASS and the service host rabbitmq.
3. Delivery is at-least-once, so Notifications needed idempotency: UNIQUE(event_id, channel) with ON CONFLICT DO NOTHING.
4. The load test showed Notifications retrying a channel with no recipient address (1 + 3 attempts) before marking it undelivered. It now skips that channel with no row and no attempt.
Remaining limits: publishing is after commit without an outbox, so a crash between commit and publish loses the event (reconciliation is the safety net for UNKNOWN payments only); the serializer accepts three event types, so PaymentRefunded is not published to the broker.

## Critique (what was wrong, unnecessary or risky)

**Draft critique from repository evidence - Nirmeen to confirm in her own words**

- `NotificationService.handle` catches ordinary exceptions per channel and continues to
  the next channel. Its retry loop allows one initial attempt and up to three retries,
  with configured delays of 1, 2 and 4 seconds; after failure the row becomes
  `UNDELIVERED`.
- `UNIQUE(event_id, channel)` and `add_if_absent` prevent a repeated event from creating
  a second notification for that channel. RabbitMQ delivery is at-least-once, so this
  idempotency is needed; duplicates can still reach the consumer.
- `InMemoryEventPublisher` implements the `publish` method and provides `subscribe` for
  in-process handlers. `RabbitMqEventPublisher` implements the same `EventPublisher`
  interface for broker publishing. Payment publishes registered result events through
  the broker publisher after its database transaction commits.
- There is no outbox. A process failure after the payment commit and before a future
  publish call can lose the notification event. The publisher interface has no ordering
  contract, so consumers should not assume ordered completion across concurrent work.

## Final code

`src/shared/events.py:41-59`:

```python
    def subscribe(
        self,
        event_type: type[DomainEvent],
        handler: EventHandler,
    ) -> None:
        self._subscriptions.append((event_type, handler))

    async def publish(self, event: DomainEvent) -> None:
        for event_type, handler in list(self._subscriptions):
            if not isinstance(event, event_type):
                continue
            try:
                await handler(event)
            except Exception:
                logger.exception(
                    "Event handler %r failed for %s",
                    handler,
                    type(event).__name__,
                )
```

`src/notifications/service.py:70-79`:

```python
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
```

`src/shared/broker/publisher.py:58-67`:

```python
    async def publish(self, event: DomainEvent) -> None:
        event_type = type(event)
        routing_key = _ROUTING_KEYS.get(event_type)
        if routing_key is None:
            raise ValueError(f"Unsupported event type: {event_type.__name__}")
        await self._publish(
            routing_key,
            serialize_event(event),
            message_id=str(event.event_id),
        )
```

### Where Observer lives in the repository

| Folder | Role |
|---|---|
| `src/shared/events.py` | Subject/publisher contract and in-process publisher/subscriptions |
| `src/payment/events.py` | Payment-result event types |
| `src/notifications/service.py` | Observer behavior: handle an event and deliver to channels |
| `src/shared/broker/publisher.py` | RabbitMQ event publisher |
| `src/workers/notifications.py` | Broker consumer that invokes the notification service |
