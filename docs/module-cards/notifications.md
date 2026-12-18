# Module card: Notifications (`src/notifications/`)

**Owner:** Nirmeen

| Field | Content |
|---|---|
| Stories covered | FR-22 (payment-result messages through SMS, push and email templates), FR-23 (retry failed delivery up to 3 times, then mark `UNDELIVERED` without changing payment state) |
| Use cases | `NotificationService.handle(event)` stores and delivers one notification per channel for a `PaymentEvent`. `process_notification_event` and `handle_notification_message` connect the service to the notifications worker. |
| ADR followed | ADR-002 (notifications are post-payment side effects handled outside the money path); ADR-003 (owns `notifications`, consumes payment events, and writes only its own records) |
| Public interface | `NotificationService(repository, senders, sleep, max_retries=3, retry_delays=(1.0, 2.0, 4.0)).handle(event)`. The service depends on `NotificationRepository` and channel senders. `build_senders` wires `SmsSender`, `PushSender` and `EmailSender`; the worker consumes `notifications.payment_events`. The package `__init__.py` exports no symbols. |
| Events in / out | Consumes `PaymentCompleted`, `PaymentFailed` and `PaymentUnknown` from queue `notifications.payment_events` (`payment.*`). `NotificationService` also renders `PaymentRefunded`, but the broker serializer does not accept that event. Payment API initiation and direct biller-result processing publish the three registered events through the shared publisher after commit. The TopUpNet callback adapter does not pass the required publisher to Payment processing, so callback outcomes are not currently wired to the broker. |
| Tests | `tests/unit/notifications/` and `tests/hard_cases/test_hc5_sms_down.py` — 78 tests collected. Broker serialization, worker and integration broker selections — 14 tests collected. Tests cover idempotency, SMS length, templates, channel isolation, retries and HC5. |
| Patterns | Observer (payment-result events notify an independent observer); see `docs/patterns/observer.md`. |
| Known limitations | A channel with a missing recipient address (`None`, empty or whitespace) is skipped before persistence and delivery, so it creates no row and makes no attempt; other addressed channels continue. There is no outbox, so a process failure between database commit and publish could lose an event. A support-approved refund publishes `PaymentRefunded`, but the broker serializer accepts only `PaymentCompleted`, `PaymentFailed` and `PaymentUnknown`, so that event is not broker-serializable. Push and email senders only simulate delivery by logging; SMS uses the configured HTTP sender (in Compose, the SMS mock). |
