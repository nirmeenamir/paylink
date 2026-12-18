# Module card: Notifications (`src/notifications/`)

**Owner:** Nirmeen

| Field | Content |
|---|---|
| Stories covered | FR-22 (payment-result messages through SMS, push and email templates), FR-23 (retry failed delivery up to 3 times, then mark `UNDELIVERED` without changing payment state) |
| Use cases | `NotificationService.handle(event)` stores and delivers one notification per channel for a `PaymentEvent`. `process_notification_event` and `handle_notification_message` connect the service to the notifications worker. |
| ADR followed | ADR-002 (notifications are post-payment side effects handled outside the money path); ADR-003 (owns `notifications`, consumes payment events, and writes only its own records) |
| Public interface | `NotificationService(repository, senders, sleep, max_retries=3, retry_delays=(1.0, 2.0, 4.0)).handle(event)`. The service depends on `NotificationRepository` and channel senders. `build_senders` wires `SmsSender`, `PushSender` and `EmailSender`; the worker consumes `notifications.payment_events`. The package `__init__.py` exports no symbols. |
| Events in / out | Consumes `PaymentCompleted`, `PaymentFailed` and `PaymentUnknown` from queue `notifications.payment_events` (`payment.*`). `NotificationService` also renders `PaymentRefunded`, but the broker serializer does not accept that event. Publishes nothing. |
| Tests | `tests/unit/notifications/` and `tests/hard_cases/test_hc5_sms_down.py` — 78 tests collected. Broker serialization, worker and integration broker selections — 14 tests collected. Tests cover idempotency, SMS length, templates, channel isolation, retries and HC5. |
| Patterns | Observer (payment-result events notify an independent observer); see `docs/patterns/observer.md`. |
| Known limitations | Payment Processing does not publish events (`src/payment` has no `publish(` call), and there is no outbox, so a process failure between database commit and publish could lose an event. Push and email senders only simulate delivery by logging; SMS uses the configured HTTP sender (in Compose, the SMS mock). The worker can deserialize only the three event types listed above. |
