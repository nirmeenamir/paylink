# PayLink event topology

## Exchanges, queues, and routing keys

| Exchange | Type | Queue | Binding / routing key |
|---|---|---|---|
| `paylink.events` | durable topic | `notifications.payment_events` | `payment.*` |
| `paylink.events` | durable topic | `reconciliation.requests` | `reconciliation.requested` |
| `paylink.events.dlx` | durable fanout | `paylink.dead_letter` | fanout |

Both consumer queues are durable and send rejected messages to
`paylink.events.dlx`. Consumers use manual acknowledgements and prefetch 10.
Malformed messages and unexpected handler errors are rejected without requeue;
database errors are nacked and requeued after a short delay.

## Payment event envelope

Payment messages use JSON with UUIDs as strings, timezone-aware datetimes in
ISO-8601 form, and `Money` values as decimal strings. The registry accepts only
`PaymentCompleted`, `PaymentFailed`, and `PaymentUnknown`.

`PaymentCompleted`:

```json
{
  "type": "PaymentCompleted",
  "event_id": "00000000-0000-4000-8000-000000000001",
  "occurred_at": "2026-12-17T10:00:00+00:00",
  "data": {
    "payment_id": "00000000-0000-4000-8000-000000000002",
    "reference": "PL-EXAMPLE-001",
    "customer_id": "00000000-0000-4000-8000-000000000003",
    "customer_phone": "REDACTED",
    "customer_email": null,
    "biller_code": "ELECTROCO",
    "amount": "100.00",
    "fee_amount": "2.50",
    "total": "102.50"
  }
}
```

`PaymentFailed` has the same common fields, with `type` set to
`PaymentFailed` and an additional string `failure_reason` in `data`:

```json
{
  "type": "PaymentFailed",
  "event_id": "00000000-0000-4000-8000-000000000004",
  "occurred_at": "2026-12-17T10:00:00+00:00",
  "data": {
    "payment_id": "00000000-0000-4000-8000-000000000005",
    "reference": "PL-EXAMPLE-002",
    "customer_id": "00000000-0000-4000-8000-000000000006",
    "customer_phone": "REDACTED",
    "customer_email": null,
    "biller_code": "AQUACO",
    "amount": "25.00",
    "fee_amount": "2.50",
    "total": "27.50",
    "failure_reason": "Biller declined the payment"
  }
}
```

`PaymentUnknown` has the same common fields as `PaymentCompleted`, with
`type` set to `PaymentUnknown`:

```json
{
  "type": "PaymentUnknown",
  "event_id": "00000000-0000-4000-8000-000000000007",
  "occurred_at": "2026-12-17T10:00:00+00:00",
  "data": {
    "payment_id": "00000000-0000-4000-8000-000000000008",
    "reference": "PL-EXAMPLE-003",
    "customer_id": "00000000-0000-4000-8000-000000000009",
    "customer_phone": "REDACTED",
    "customer_email": null,
    "biller_code": "TOPUPNET",
    "amount": "50.00",
    "fee_amount": "1.00",
    "total": "51.00"
  }
}
```

## Publishers and consumers

- Payment initiation and biller-result processing publish registered payment
  events through the shared `EventPublisher` after the database transaction
  commits. Reconciliation injects the same publisher when it resolves an
  `UNKNOWN` payment. The outbox is not implemented, so a process failure
  between commit and publish can still lose an event.
- **NOT WORKING:** the TopUpNet callback adapter calls Payment processing
  without its required `publisher` argument. Callback outcomes therefore fail
  before they can publish; the Biller Integration owner needs to wire the
  shared publisher into that adapter.
- Support-approved refunds emit `PaymentRefunded`, but the broker serializer's
  registry accepts only `PaymentCompleted`, `PaymentFailed` and
  `PaymentUnknown`; `PaymentRefunded` is not broker-serializable.
- `notifications-worker` consumes `payment.*`. It stores one notification for
  each `(event_id, channel)`; the database unique constraint makes repeated
  broker delivery idempotent. Delivery attempts remain managed by the
  Notifications service (one initial attempt plus up to three retries).
- `reconciliation-worker` publishes one `reconciliation.requested` message
  per active biller for the previous UTC day at `RECONCILIATION_RUN_AT`
  (default `00:30`). It also consumes those requests, downloads the biller's
  settlement CSV, and persists the reconciliation report. This request is a
  scheduled batch trigger, not a payment event.

RabbitMQ messages are persistent and delivery is at-least-once. A worker
acknowledges after its database transaction commits. Rejected messages are
available in `paylink.dead_letter`.

## Running locally

Start the services with `docker compose up --build`. RabbitMQ's management UI
is available at `http://localhost:15672`; AMQP is available to Compose services
as `rabbitmq:5672`. Development credentials are configured through
`RABBITMQ_DEFAULT_USER`, `RABBITMQ_DEFAULT_PASS`, and `RABBITMQ_URL`.

Run reconciliation immediately for the previous UTC day:

```powershell
docker compose run --rm reconciliation-worker --run-now
```

Or specify a UTC date:

```powershell
docker compose run --rm reconciliation-worker --run-now --day 2026-12-16
```
