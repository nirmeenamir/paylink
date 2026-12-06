# Module Communication

PayLink is a modular monolith. Modules communicate through direct service calls,
events, a message broker, or ports/adapters.

## Direct service calls

The default for the main use-case path. One application service calls another
module's service directly, in the same process.

Example: `PaymentService` calls `FeeService`, `FraudChain`, `WalletService`, and
`AuditLogService`.

Use it for:
- Core payment flow
- Money movement and wallet holds/charges
- Audit logging
- Anything that must commit in one database transaction

Trade-off: simple and transactional, but modules depend on each other's
service interfaces.

## Events

In-process publish/subscribe for side effects after a database commit.

A module publishes a `DomainEvent`; zero or more subscribers react.

Example: `PaymentCompleted` -> `NotificationService` sends a receipt.

Use it for:
- Notifications
- Analytics or optional side effects
- Reactions that should not fail the main use case

Trade-off: loose coupling, but events are not persisted or retried. Do not use
events for audit or money movement. Publish only after the transaction commits.

## Broker

A durable external message queue such as RabbitMQ, Kafka, or Redis Streams.
Publishers send messages to the broker; consumers process them independently.

Example: publish `PaymentCompleted` to a broker so notification workers can
consume it even if the API process restarts.

Use it for:
- Durable asynchronous delivery
- Retrying failed side effects
- Fan-out to multiple consumers
- Decoupling future services or workers

Trade-off: adds infrastructure, operations, serialization, versioning, and
at-least-once delivery concerns. Consumers must be idempotent. In a monolith,
use it with an outbox rather than publishing directly from application code.
It is not needed for Phase 1.

## Ports / adapters

A port is an interface owned by the calling module. An adapter implements that
port for a specific external system or technology.

Example: `BillerAdapter` is the port; `ElectroCoAdapter`, `AquaCoAdapter`, and
`TopUpNetAdapter` are adapters. The same pattern fits SMS, email, push, card
providers, and a broker client.

Use it for:
- External billers and providers
- Swappable implementations
- Test fakes

Trade-off: hides protocol details and supports adding a biller without changing
other modules, at the cost of one extra abstraction layer.

## Quick guide

| Need | Use |
|---|---|
| Core payment flow | Direct service call |
| Money movement or audit | Direct service call, same transaction |
| Post-commit side effect | Event |
| Durable async delivery or retries | Outbox + broker |
| External biller, SMS, push, card | Port + adapter |
| Another module's data | Its service or query port, never its tables |
