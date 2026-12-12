002 module communication
 · MD
# ADR-002: How modules communicate
 
**Status:** Accepted  
**Date:** 2026-12-06 (amended 2026-12-11)
 
## Context
 
Some steps must be immediate and consistent: fraud checks, fees, holding money, audit logging, calling the biller. Other steps happen after the payment result and must never stop the payment: SMS, email and push notifications, and nightly reconciliation. Hard case 5 requires that a payment still completes when the SMS provider is down.
 
The brief requires Notifications and Reconciliation to be separated through a message broker or event bus (or an equivalent service split) and to run in Docker Compose.
 
## Options
 
| Option | Pros | Cons |
|---|---|---|
| A. Direct service calls everywhere | Simplest, transactional, easy to follow | Payment code is coupled to Notifications. A slow or failing SMS can slow or break the payment |
| B. In-process events (publish/subscribe after commit) | Decoupled, no extra infrastructure | Events are not stored or retried. They are lost if the application crashes. Consumers cannot run as separate workers |
| C. Message broker (RabbitMQ) | Messages are stored until consumed. Consumers run as separate workers. Retries and dead-letter queues are built in | One more container. Messages can arrive twice, so consumers must handle duplicates. Results arrive slightly later |
 
## Decision
 
Use a mix.
 
**Money path** (Fraud, Fees, Wallet, Payment, AuditLog, Biller Integration): direct service calls inside one database transaction, so the result is immediate and consistent. Events are never used for money movement or audit. Billers, SMS, email and push are reached through ports and adapters.
 
**Notifications:** a separate worker fed by events. Payment Processing publishes `PaymentCompleted`, `PaymentFailed` and `PaymentUnknown`. Events are published only after the payment change is saved.
 
**Reconciliation:** a separate scheduled worker (the brief's "equivalent service split"). It runs at night, reads the settlement file, reads the day's payments through the Payment query port, and records the differences. It does not listen to events, because it works on a whole day of payments, not on one payment at a time. It uses the same codebase and the same database as the core, in its own container.
 
**Delivery to Notifications:** RabbitMQ with a separate worker in Docker Compose. The event is saved in an outbox in the same transaction as the payment, and a relay publishes it to the broker. We build it in two steps: first publish right after the database commit, then add the outbox.
 
**Other rules:**
 
- Consumers must be idempotent: the same event twice has the effect of once.
- Notification retry (3 times, then `UNDELIVERED`) is done inside the Notifications module, which counts attempts in its own table.
- Reconciliation never changes a payment directly. When the settlement file confirms or rejects an Unknown payment, it asks Payment Processing to do it.
- The TopUpNet callback enters through Biller Integration and calls Payment directly. A repeated callback is ignored and logged (hard case 6).
 
**Broker choice:**
 
| Broker | Why / why not |
|---|---|
| RabbitMQ (chosen) | Simple to run (one container). Acknowledgements, retries and dead-letter queues fit our retry rule |
| Redis Streams | Lighter, but fewer routing and dead-letter features |
| Kafka | Very scalable, but more complex to run than a load of 100 payments per second needs |
 
## Consequences
 
- A payment never waits for or fails because of a notification.
- Notifications and Reconciliation can be restarted or scaled alone.
- Delivery is at-least-once, so consumers must be idempotent.
- Until the outbox is built, a crash after saving a payment and before publishing the event can miss a notification. Money is not affected, and reconciliation catches the payment later.
- Docker Compose gets the broker and both workers, with health checks.
- The reconciliation report is ready after the nightly run, not in real time.
- Results such as receipts can arrive a few seconds after the payment completes.
 
## Revisit when
 
Event volume or ordering needs outgrow RabbitMQ, or consumers need to replay old events (consider Kafka).
