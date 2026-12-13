# ADR-001: Architecture style
 
**Status:** Accepted  
**Date:** 2026-12-06 (amended 2026-12-11)
 
## Context
 
PayLink holds customers' money, so correctness comes first: a payment must never be charged twice or leave the wallet in a wrong state. Billers use different protocols (REST, XML, callbacks) and they change over time (for example ElectroCo v2), so biller details must stay isolated.
 
The brief sets these targets, and the architecture must support them:
 
| Quality | Target | What it means for the design |
|---|---|---|
| Correctness | Zero double charges, zero negative balances | Holding money, writing the ledger and changing the payment state succeed or fail together |
| Auditability | Every money movement has an audit record | The audit record is saved together with the movement |
| Resilience | A broken biller or SMS provider must not stop other payments | Side effects are separated from the money path |
| Modifiability | A new biller or ElectroCo v2 changes only Biller Integration and configuration | The core never knows biller protocols |
| Performance | 100 payments per second for 1 minute | One application with one database is enough |
 
The brief asks for a layered or hexagonal modular monolith first, then Notifications and Reconciliation separated through a broker, an event bus, or an equivalent service split, all running in Docker Compose. The whole system must start with one `docker compose up`.
 
## Options
 
| Option | Pros | Cons |
|---|---|---|
| Layered monolith | Simple and familiar | Business code often ends up depending on DB/HTTP details, so a biller change can reach other layers |
| Hexagonal modular monolith | Domain is independent of DB and HTTP. Each biller is an adapter behind one port. Easy to test with fakes. One deployable core and one database | A few more files (ports and adapters). Needs discipline to keep the domain clean |
| Microservices | Each service scales and deploys alone. Fits systems with many independent teams | The hold and the payment state would live in different databases, so we would need sagas. The audit record could not be saved in the same transaction as the money movement. Two simultaneous payments on one wallet (hard case 4) become a distributed problem instead of one database lock. Many services to run and debug |
 
## Decision
 
- **Internal structure:** hexagonal (ports and adapters).
- **Deployment:** modular monolith (one core application, one database, modules with clear boundaries).
- **Separated parts:** Notifications and Reconciliation run as separate workers in Docker Compose (see ADR-002). This is a service-based style, not full microservices.
 
Ports are owned by the module that calls them. For example, the `BillerAdapter` port lives in `src/payment`, and the biller adapters in `src/biller_integration` implement it. Payment never imports a concrete adapter, so adding a biller changes only `src/biller_integration` and configuration.
 
## Consequences
 
- **Safety:** wallet and payment share one database, so a hold and the payment state change happen in one transaction (all or nothing). No saga is needed.
- **Modifiability:** a new biller or ElectroCo v2 changes only `src/biller_integration` and configuration.
- **Testability:** the domain is tested with fake adapters, without network.
- **Simplicity:** one core deployable is easy to test, deploy and roll back.
- **Resilience:** a failure in Notifications or Reconciliation does not stop payments, and a failure in the core does not stop those workers from being restarted on their own.
- More structure than a plain layered design.
- A crash in the core application affects the modules inside the core.
 
## Revisit when
 
The load grows far beyond the target, or parts of the system need to be released independently by separate teams. Before splitting the money path further, a safe replacement for the single transaction must be designed.
 