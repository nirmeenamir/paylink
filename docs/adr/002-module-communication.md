# ADR-002: How modules communicate

Status: Accepted
Date: 2026-12-06

## Context
Some steps must be immediate and consistent: fraud checks, fees, holding
money, calling the biller. Other steps happen after the payment result and
must never stop the payment: SMS/email/push notifications and nightly
reconciliation. Hard case 5 requires that a payment still completes when the
SMS provider is down.

## Options
| Option | Pros | Cons |
|---|---|---|
| A. Direct calls everywhere | Simplest, easy to follow | Payment code is coupled to Notifications. A slow or failing SMS can slow or break the payment |
| B. Events inside the application (in-memory bus) | Decoupled, no extra infrastructure | Events are lost if the application crashes. Consumers cannot run as separate workers |
| C. Message broker (RabbitMQ) | Messages are stored until consumed. Consumers run as separate workers. Retries and dead-letter queues are built in | One more container. Messages can arrive twice, so consumers must handle duplicates. Results arrive slightly later |

## Decision
Use a mix:
- Money path (Fraud, Fees, Wallet, Payment, Biller Integration): direct calls
  inside one transaction, so the result is immediate and consistent.
- Notifications and Reconciliation: events. Payment Processing publishes
  PaymentCompleted, PaymentFailed and PaymentUnknown. We first use the
  in-application bus (option B) and then move to RabbitMQ (option C) with
  separate workers in docker compose.

Broker choice:
| Broker | Why / why not |
|---|---|
| RabbitMQ (chosen) | Simple to run (one container), acknowledgements, retries and dead-letter queues fit our retry rule |
| Redis Streams | Lighter, but fewer routing and dead-letter features |
| Kafka | Very scalable, but too heavy for our size and 3 weeks |

## Consequences
+ A payment never waits for or fails because of a notification.
+ Notifications and Reconciliation can be restarted or scaled alone.
- Delivery is at-least-once, so consumers must be idempotent (the same event
  twice has the effect of once).
- If the application crashes right after saving a payment and before
  publishing the event, a notification can be missed. Money is not affected,
  and reconciliation catches the payment later.