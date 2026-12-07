# ADR-001: Architecture style

Status: Accepted
Date: 2026-12-06

## Context
PayLink holds customers' money, so correctness comes first: a payment must
never be charged twice or leave the wallet in a wrong state.
Billers use different protocols (REST, XML, callbacks) and they change over
time (for example ElectroCo v2), so biller details must stay isolated.
The team is 4 people with about 3 weeks, and the whole system must start with
one `docker compose up`, so we want few deployable services.

## Options
| Option | Pros | Cons |
|---|---|---|
| Layered monolith | Simple and familiar | Business code often ends up depending on DB/HTTP details, so a biller change can reach other layers |
| Hexagonal modular monolith | Domain is independent of DB and HTTP. Each biller is an adapter behind one port. Easy to test with fakes. One deployable and one database | A few more files (ports and adapters). Needs discipline to keep the domain clean |
| Microservices | Each service scales and deploys alone | The hold and the payment state would live in different databases, so we would need sagas. Many services to run and debug |

## Decision
- Internal structure: hexagonal (ports and adapters).
- Deployment: modular monolith (one application, one database, modules with
  clear boundaries). Notifications and Reconciliation are later split into
  separate workers (see ADR-002).
- Ports are owned by the module that calls them. For example, the
  BillerAdapter port lives in src/payment, and the biller adapters in
  src/biller_integration implement it. Payment never imports a concrete
  adapter, so adding a biller changes only src/biller_integration and
  configuration.

## Consequences
+ Safety: wallet and payment share one database, so a hold and the payment
  state change happen in one transaction (all or nothing). No saga needed.
+ Modifiability: a new biller or ElectroCo v2 changes only
  src/biller_integration and configuration.
+ Testability: the domain is tested with fake adapters, without network.
+ Simplicity: one deployable is easy to test, deploy and roll back.
- More structure than a plain layered design.
- A crash in the main application affects all its modules (mitigated by
  running Notifications and Reconciliation as separate workers).