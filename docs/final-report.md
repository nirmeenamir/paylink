# PayLink — Phase 2 Final Report

**Year Work Project · Phase 2 · 18 December 2026**

PayLink is a bill-payment and wallet backend (Python 3.12, FastAPI, PostgreSQL,
RabbitMQ, Docker Compose). Customers register, fund a wallet, pay electricity
and water bills and mobile top-ups through three live billers (ElectroCo,
AquaCo, TopUpNet), and receive SMS, push and e-mail notifications. The catalog
also seeds a NETCO "Internet bill" service with its tiered fee rule, but there
is no NetCo adapter or mock yet, so internet payment is not wired end to end
(see Known limitations). A nightly reconciliation worker compares PayLink
records with biller settlement files.

**Team and roles**

| Member | Modules (code, tests, migrations, module card) | Undercurrent role |
|---|---|---|
| Abdallah | Accounts and Wallet (`src/identity/`, `src/wallet/`) + Payment Processing (`src/payment/`) | Requirements and Product lead |
| Sama | Biller Integration (`src/biller_integration/`) + Biller Catalog (`src/biller_catalog/`) | Architecture lead |
| Nirmeen | Notifications (`src/notifications/`) + Reconciliation (`src/reconciliation/`) | Quality and DevOps co-lead (DevOps/runtime) |
| Habiba | Fees and Commissions (`src/fees/`) + Fraud Checks (`src/fraud/`) | Quality and DevOps lead (testing/quality); compiled this report |

**Repository state:** `main` at `e4a06c7` (after PR #101); 332 commits; 36 REST
endpoints in OpenAPI; 18 database tables in 15 Alembic migrations with a single
head (`c3d4e5f6a7b8`); CI green (run `50332175637`).

---

## 1. Architecture overview

### 1.1 Style and decisions

PayLink is a **hexagonal modular monolith** with two separated event workers
(ADR-001, `docs/adr/001-architecture-style.md`). The money path (Fraud, Fees,
Wallet, Payment, Audit, Biller Integration) runs as direct service calls inside
one database transaction; Notifications and Reconciliation run as separate
workers in Docker Compose. Three ADRs record the decisions with options and
trade-offs:

- **ADR-001 — architecture style:** layered monolith vs hexagonal modular
  monolith vs microservices. Chosen: hexagonal modular monolith. Wallet and
  payment share one database, so a hold and the payment state change are one
  atomic transaction (no saga); a biller change stays inside Biller Integration.
- **ADR-002 — module communication:** direct calls everywhere vs in-process
  events vs a message broker. Chosen: direct calls in the money path; RabbitMQ
  (`paylink.events` topic exchange) for post-commit payment events to
  Notifications; Reconciliation is a scheduled worker that queries Payment
  through its public interface. Consumers are idempotent.
- **ADR-003 — data ownership:** shared database with no ownership vs one owner
  per table vs database per module. Chosen: one owner module per table; other
  modules use the owner's public service or query port. Foreign keys across
  modules are allowed for integrity, code does not join across modules.

### 1.2 Modules and data ownership

| Module | Folder | Owned tables | Public interface (examples) |
|---|---|---|---|
| Accounts and Wallet | `src/identity/`, `src/wallet/` | `users`, `wallets`, `ledger_entries` | `register`, `login`, `block_user`, `is_blocked`; `top_up`, `hold`, `release`, `charge`, `credit_commission`, `credit_refund`, `get_wallet` |
| Biller Catalog | `src/biller_catalog/` | `billers`, `biller_services`, `service_fields` | `get_payable_service`, `check_payment_input`, `get_biller_code`, catalog API |
| Payment Processing | `src/payment/` | `payments`, `payment_status_history`, `idempotency_records`, `refund_requests` | `inquire_bill`, `create_payment`, `create_agent_payment`, `apply_biller_result`, `get_payment`, `search_payment`, `request_refund`, `approve_refund`, `release_failed_payment`, `get_daily_totals`, `total_paid_on`, `count_since` |
| Biller Integration | `src/biller_integration/` | none | implements `BillerAdapter` port (ElectroCo v1/v2, AquaCo, TopUpNet), `callback_router` (`POST /callbacks/topupnet`) |
| Fees and Commissions | `src/fees/` | `fee_rules`, `limit_configs`, `commissions` | `FeeService`, `FeeAdminService`, `CommissionService`, `build_fee_service`, `build_commission_service`, fees admin routes |
| Fraud Checks | `src/fraud/` | none | `build_fraud_chain(db, clock)`, `FraudChain.check(FraudRequest)` |
| Notifications | `src/notifications/` | `notifications` | worker consuming `payment.*`; `NotificationService.handle` |
| Reconciliation | `src/reconciliation/` | `settlement_records`, `reconciliation_reports`, `reconciliation_differences` | scheduled worker; `ReconciliationService.run` |
| Shared | `src/shared/` | `audit_logs` | `AuditLogService`, `EventPublisher`, RabbitMQ broker, `Money`, error handlers |

### 1.3 Money path and event flow

A payment (`POST /api/payments` or `POST /api/agents/payments`) goes through:

1. **Payment** validates input against the Catalog, loads the fee quote and
   limits from **Fees** (`build_fee_service`), and checks the idempotency key.
2. **Fraud** runs the chain (daily limit → velocity → blocked account) with
   limits from Fees, history from Payment and blocked state from Identity.
3. **Wallet** holds `amount + fee` on the customer's wallet (row lock, atomic).
4. **Biller Integration** adapter sends the payment in the biller's own format
   (REST/JSON for ElectroCo, SOAP-style XML for AquaCo, async REST for
   TopUpNet). Timeout → `UNKNOWN`, funds stay held.
5. On confirmation: **Wallet** charges the hold and credits the agent
   commission (40 % of the fee), **Fees** records the `commissions` row
   (`CommissionService.record`, idempotent per payment), and **Audit** writes
   the records. On refusal: the hold is released once and the payment becomes
   `REFUNDED`.
6. After the commit, Payment publishes `PaymentCompleted`, `PaymentFailed` or
   `PaymentUnknown` to RabbitMQ; the **Notifications** worker consumes it and
   sends SMS/push/e-mail (retry 1 + 3 attempts, then `UNDELIVERED`).
7. **Reconciliation** runs nightly (or on demand), reads the biller settlement
   CSV, matches by `biller_transaction_id` then reference, records differences
   without changing payment state, and resolves `UNKNOWN` payments through
   Payment's public service.

Post-commit events are at-least-once; consumers are idempotent
(`UNIQUE(event_id, channel)` for notifications). The RabbitMQ topology
(`paylink.events`, `notifications.payment_events`, `reconciliation.requests`,
dead-letter queue) is documented in `docs/event-topology.md`.

### 1.4 Quality analysis (performance, availability, modifiability)

| Quality | Target | Evidence and result |
|---|---|---|
| Correctness (NFR-1) | 0 double charges, 0 negative balances | HC1, HC4, HC6 pass on PostgreSQL; `tests/nfr/test_nfr1_correctness.py` sends 100 parallel payments on one 1,000 EGP wallet: 2 completed, 98 rejected, balance 295.00 EGP, no negative balance, no double charge. |
| Performance (NFR-2) | 100 payments/s for 1 minute | Component-level mock run reached 100.00/s (PASS at component level). Full payment path measured **FAIL**: 7.68 completed payments/s (461 completed payments in 60 s) against 100/s; logs show SQLAlchemy `QueuePool` (5 + 10) exhaustion. Evidence: `docs/nfr/nfr-2-performance.md` and CSVs in `docs/nfr/evidence/`. |
| Resilience (NFR-3) | One biller down does not stop others; SMS down does not stop payment | Adapter-level NFR-3 tests (30 requests to each of two healthy billers while the third is down; SMS down leaves notification `UNDELIVERED` after 4 attempts); HC2 (timeout → `UNKNOWN`, hold kept), HC3 (refusal → release), HC5 (SMS down, payment completes). |
| Modifiability (NFR-4) | 0 changed files outside Biller Integration + config | ElectroCo v2 change: 3 production files in `src/biller_integration/`, 0 files in other modules; the only file outside is the new adapter unit test `tests/unit/test_electroco_v2.py`. HC8 adds a new biller through an adapter + registration with no changes to existing modules. |
| Auditability (NFR-5) | Every money movement audited with who, when, why | `tests/integration/test_nfr5_auditability.py` compares ledger entries with audit rows (top-up, hold, charge, fee income, commission, release, refund, admin fee change): counts equal, every row has actor, time and reason. |
| Testability (NFR-6) | ≥ 70 % domain coverage, 8 hard-case tests | Coverage gate active in CI; current domain coverage **96.45 %**; 1,259 unit tests; all 8 hard cases pass. |
| Configurability (NFR-7) | Business values in configuration, not code | `config/business.yaml` + `PAYLINK_` env overrides (`BusinessConfig`); tests change commission rate, promotion fee, biller timeout and velocity settings and observe the next call; `scripts/nfr7_business_numbers.py` scans `src/` for hard-coded business numbers (clean). |

---

## 2. Pattern catalogue

Each pattern has a full note in `docs/patterns/` (problem, code before, AI
refactoring prompt and answer, critique, final code). The mapping table below
is also in `docs/patterns/README.md`.

| Pattern | Where in the repository | Note |
|---|---|---|
| Strategy | `src/fees/domain/strategies.py`, `src/fees/domain/config.py`, `src/fees/domain/fee_rule.py` | `docs/patterns/strategy.md` |
| Chain of Responsibility | `src/fraud/domain/rule.py`, `chain.py`, `daily_limit.py`, `velocity.py`, `blocked_account.py`, `src/fraud/factory.py` | `docs/patterns/chain-of-responsibility.md` |
| Observer | `src/shared/events.py`, `src/payment/events.py`, `src/notifications/service.py`, `src/shared/broker/publisher.py`, `src/workers/notifications.py` | `docs/patterns/observer.md` |
| State | `src/payment/domain/payment_state.py`, `payments.py`, `enums.py`, `src/payment/services/initiation.py`, `processing.py`, `refund.py` | `docs/patterns/state.md` |
| Command | `src/identity/service.py`, `src/wallet/service.py`, `src/payment/services/*.py`, and the routes that call them | `docs/patterns/command.md` |
| Singleton | `src/core/database.py` (`engine`, `AsyncSessionLocal`, `get_session`), `src/core/config.py`, `src/identity/dependency.py` | `docs/patterns/singleton.md` |

**Strategy (Fees, Habiba).** Problem: three fee shapes (fixed 2.50 EGP for
electricity/water; 1.5 % with 1 EGP minimum for mobile top-up; tiered 2/4 EGP
at 200 EGP for internet) that an admin can change without redeploying.
Solution: `FeeStrategy` with `FixedFeeStrategy`, `PercentageFeeStrategy`,
`TieredFeeStrategy`; `FeeRule` holds promotion dates and delegates to the
strategy. Critique: the amount guard moved to the base class but a subclass
that overrides `calculate` can skip it; `TieredFeeStrategy` does not validate a
negative threshold; during a promotion `amount = 0` is accepted while
off-promotion it is rejected.

**Chain of Responsibility (Fraud, Habiba).** Problem: daily limit, velocity and
blocked-account checks must stop at the first failure with a clear code and
reason. Solution: `FraudRule` links (`set_next`) and `FraudChain` runs the first
link; rules return `FraudResult` with `FraudCode`. Critique: `FraudResult.code`
is still a plain `str`; `FraudChain` mutates the passed rule instances, so the
same rule objects cannot be shared between two chains; recursive `handle` is
fine for three rules.

**Observer (Notifications, Nirmeen).** Problem: payment must not depend on SMS,
push or e-mail providers (HC5). Solution: Payment publishes events after commit
through `EventPublisher`; `RabbitMqEventPublisher` sends them to RabbitMQ;
`NotificationService` consumes them and stores one row per
`(event_id, channel)`. Critique: `PaymentRefunded` is not yet in the broker
serializer/routing map; there is no transactional outbox.

**State (Payment, Abdallah).** Problem: 8 payment states and 9 allowed
transitions. Solution: `PaymentState` abstract class with 8 concrete state
classes; `Payment.transition(event)` delegates to the current state; final
states reject every event. Critique: `_STATE_CLASSES` duplicates the status
declared by each state class; `Payment.reconcile_outcome` is a stale
`NotImplementedError` stub.

**Command (Identity/Wallet/Payment, Abdallah).** Problem: operations invoked
from HTTP routes, callbacks, the reconciliation worker and other services.
Solution: module-level async functions receiving the shared `AsyncSession`
(functional use of Command principles), keeping one explicit transaction
boundary as ADR-002 requires. Critique: no common `Command` interface or
polymorphic `execute()`; the pattern is a convention, not an enforced contract.

**Singleton (Core database, Abdallah).** Problem: one connection pool per
worker, but a separate session per request/transaction. Solution: one
`engine` and `AsyncSessionLocal` created at import time in
`src/core/database.py`; `get_session()` yields and closes a session. Critique:
scope is one worker process; uniqueness relies on convention; callers own the
commit.

---

## 3. Test and coverage results

### 3.1 Suite size and coverage

| Suite | Tests | Notes |
|---|---|---|
| Unit (`tests/unit/`) | 1,028 collected | Fees 194, Fraud 52, Identity 129, Wallet 49, Payment 141, Notifications 81, Reconciliation 33, adapters/catalog/shared 349 (38 of the catalog service tests are integration-marked) |
| Mocks (`tests/mocks/`) | 239 | ElectroCo v1/v2, AquaCo, TopUpNet, SMS mocks and common controls |
| Integration (`tests/integration/`) | 30 | API contract (≥ 20 endpoints, ≥ 10 tables), fees admin routes, ElectroCo v2 mock, broker workers, reconciliation SQL adapters, NFR-5 auditability, event flow |
| Hard cases (`tests/hard_cases/`) | 14 | HC1–HC8, all real tests, no skips |
| NFR (`tests/nfr/`) | 4 | NFR-1 (1), NFR-3 (3) |
| Root and config (`tests/*.py`, `tests/config/`) | 30 | health (1), error handlers (7), business config (22) |
| **Total collected** | **1,345** | CI unit job: **1,259 passed, 86 deselected**; CI integration job (PostgreSQL + RabbitMQ): **86 passed** (30 integration + 14 hard cases + 4 NFR + 38 catalog service tests marked integration) |

Coverage is measured on `*/domain/*` with a 70 % gate (`.coveragerc`,
`--cov-fail-under=70` in CI). Current result in CI: **96.45 %** line coverage
(`src/fees/domain` 100 % except `admin.py` 88 %, `strategies.py` 98 % and
protocol bodies; `src/fraud/domain` 100 % except protocol bodies and one branch
in `rule.py`; `src/payment/domain` 96 %). The CI job prints the percentage in
the job summary and uploads `coverage.xml`.

### 3.2 TDD evidence

`docs/tdd-evidence.md` records **17 features** with separate
`test(red)` → `feat(green)` → `refactor` commits, each with the failing test
output and the green result (more than the required 3). Examples:

| # | Feature | Owner | Red → Green → Refactor |
|---|---|---|---|
| 1 | Fee strategies, promotion and commission | Habiba | `f908a03` → `36c79f6` → `f27745e` |
| 2 | Fraud chain (daily limit, velocity, blocked account) | Habiba | `8ab9394` → `1904907` → `0230480` |
| 4 | Identity accounts: security, registration, blocking, routes | Abdallah | `675668d` → `16fed15` → `f3b4264` |
| 5 | Notification service (retry 3 times, then UNDELIVERED) | Nirmeen | `365702d` → `1ae07c0` → `27c45e3` |
| 10 | Biller adapter factory (HC8) | Sama | `332c2ff` → `eac2b1b` → `e8476e6` |
| 15 | CommissionService totals and public export | Habiba | `4a1506c` → `a7b0f09` → `c03f7c1` |
| 17 | Payment domain, services, routes and hard cases | Abdallah | `c785fcf` → `3208774` → `5440ec5` |

### 3.3 Hard cases (Brief §2.7)

All eight are automated tests that pass in the CI integration job on PostgreSQL
(14 tests in total; the CI job prints each HC1–HC8 result in the job summary):

| Case | Situation | Test | Result |
|---|---|---|---|
| HC1 | Same payment sent twice | `test_hc1_idempotency.py::test_hc1_idempotency` | PASS: one payment, one charge, replay returns the first result |
| HC2 | ElectroCo answers after 12 s | `test_hc2_biller_timeout.py::test_hc2_biller_timeout` | PASS: `UNKNOWN`, money stays held |
| HC3 | AquaCo refuses with an error code | `test_hc3_biller_refusal.py::test_hc3_biller_refusal` | PASS: `REFUNDED`, hold released once, SMS with reason |
| HC4 | Two concurrent payments, balance covers one | `test_hc4_concurrent_payments.py::test_hc4_concurrent_payments` | PASS: one `COMPLETED`, one `REJECTED`, no negative balance |
| HC5 | SMS provider down on completion | `test_hc5_sms_down.py` (3 tests) | PASS: payment completes, SMS `UNDELIVERED` after 4 attempts |
| HC6 | TopUpNet callback twice | `test_hc6_duplicate_callback.py::test_hc6_duplicate_callback` | PASS: completes once, duplicate ignored and logged |
| HC7 | Settlement lists a Failed payment | `test_hc7_settlement_mismatch.py` (4 tests) | PASS: difference flagged, state unchanged |
| HC8 | New biller | `test_hc8_new_biller.py` (2 tests) | PASS: adapter + registration only; other modules untouched |

### 3.4 NFR measurements

| NFR | Result | Evidence |
|---|---|---|
| NFR-1 Correctness | PASS: HC1/HC4/HC6 + 100 parallel payments on one wallet (2 completed, 98 rejected, 0 negative, 0 double charges) | `docs/nfr/nfr-1-correctness.md` |
| NFR-2 Performance | Component level 100.00/s PASS; full payment path **FAIL** 7.68 completed/s vs 100/s (pool exhaustion 5 + 10) | `docs/nfr/nfr-2-performance.md`, `docs/nfr/evidence/` |
| NFR-3 Resilience | PASS at adapter/service level (60 healthy requests per case while one biller is down; SMS outage leaves `UNDELIVERED`); payment-level paths covered by HC2/HC3/HC5 and the demo flow | `docs/nfr/nfr-3-resilience.md` |
| NFR-4 Modifiability | PASS: ElectroCo v2 changed 3 files in `src/biller_integration/` + 1 new test; 0 production files outside | `docs/nfr4-electroco-v2.md`, `scripts/nfr4_changed_files.py` |
| NFR-5 Auditability | PASS: ledger entries = audit rows, each with actor, time and reason | `tests/integration/test_nfr5_auditability.py` |
| NFR-6 Testability | PASS: 96.45 % domain coverage (gate 70 %), 8 hard cases in CI | CI job summary, `.coveragerc` |
| NFR-7 Configurability | PASS: config-driven fees/commission/limits/velocity/timeouts; no hard-coded business numbers | `scripts/nfr7_business_numbers.py`, `tests/unit/fees/test_nfr7_configurability.py`, `tests/unit/fraud/test_nfr7_configurability.py` |

---

## 4. Pipeline and deployment

`README.md` gives the two-command start (`cp .env.example .env` then
`docker compose up -d --build`). Compose starts the API, PostgreSQL, RabbitMQ,
both workers and four mock services (ElectroCo, AquaCo, TopUpNet, SMS); the app
applies migrations and seeds the catalog and fee rules on startup.

**GitHub Actions (`ci.yml`), on every push and pull request:**

1. **Lint and unit tests** — `ruff check .`; `pytest -m "not integration and not load"`
   with `--cov --cov-config=.coveragerc --cov-fail-under=70`; coverage
   percentage added to the job summary; `coverage.xml` uploaded.
2. **Integration tests (PostgreSQL)** — PostgreSQL 16 and RabbitMQ services;
   `alembic upgrade head` and `alembic check`; `pytest -m integration -v`
   including HC1–HC8; a summary step lists each hard case and fails if one is
   missing.
3. **Compose check and images** — validates Compose, builds all images,
   smoke-starts the stack and checks app and worker health.
4. **Deploy (self-hosted)** — on pushes to `main` only, after the three jobs
   pass: runs `scripts/deploy.ps1` on the `self-hosted, windows,
   paylink-deploy` runner, which builds tagged images (`paylink-<service>:<sha>`),
   starts the stack, runs `scripts/healthcheck.ps1` (180 s timeout) and records
   the last-good SHA. On failure it restores the last-good image set and
   re-checks health; rollback is image-only (migrations are not downgraded).
   `scripts/deploy.ps1 -SimulateFailure` demonstrates the rollback path
   (`docs/deployment.md`).

**Verified runs:** first deploy
`https://github.com/nirmeenamir/paylink/actions/runs/50288798911` (commit
`8090838`); rollback demo
`https://github.com/nirmeenamir/paylink/actions/runs/50295367817` (simulated
failure rolled back to `4b85797`, health `GET /health = 200`, workers healthy
with 0 restarts); latest main CI run `50332175637` (`e4a06c7`) all jobs
success (the `deploy-manual` run `50334777381` is the intentional
simulate-failure rollback demo and is expected to report failure).

**Deployment comparison (one page, `docs/deployment-comparison.md`):** local
Compose (no separate cloud charge, single machine, no failover) vs one EC2
t3.medium VM (about $30.37/month, single failure domain) vs managed containers
(about $49.04/month baseline: four minimum Fargate tasks + RDS db.t3.micro
floor; about $50.82/month on the busiest day with extra replicas). Scaling,
availability, operational effort and security/data-residency risk are compared
in the same table.

**ElectroCo API v2 change request:** the change adds v2 field names
(`meter_no`, `merchant_ref`, `amount_piasters`, `tx_id`, `result`, `error`),
pound → piaster conversion and HMAC-SHA256 signing behind
`ELECTROCO_API_VERSION` (default `v1`). Changed files: `src/biller_integration/electroco.py`,
`src/biller_integration/config.py`, `src/biller_integration/factory.py` (all
inside Biller Integration) and the new `tests/unit/test_electroco_v2.py`. No
other module, configuration file or existing test changed
(`docs/nfr4-electroco-v2.md`). The ElectroCo mock now exposes both v1 and v2
and `tests/integration/test_electroco_v2_mock.py` runs the real adapter
against it.

---

## 5. Lessons about AI

Numbers from `docs/prompt-log.md` (62 entries: 13 in Phase 1, 49 in Phase 2;
the brief asks for at least 5 new entries and at least 5 rejected or fixed
answers).

**Phase 2 prompt log: 49 entries**

| Verdict | Entries |
|---|---|
| Accepted as proposed | 15 |
| Accepted with fixes (`Accepted/Fixed`) | 5 |
| Fixed after review | 14 |
| Rejected (`Rejected`, `Rejected/Fixed`) | 3 |
| Pending team review | 12 |

Entries whose verdict includes a fix or a rejection: **26 of 49 (53 %)**.
Authors: Nirmeen 20, Abdallah 16, Habiba 10, Sama 3. Tools: opencode
(`deepseek-v4.1-flash-free`) 16, Claude Code (`deepseek-v4.1-flash`) 10,
GitHub Copilot Agent mode 10, Copilot SDK 9, Claude (Sonnet 5.5) 3, Claude chat
1.

**Where AI helped**

- **Speed on well-specified work:** scaffolding and tests. Example: the fee
  strategies, fraud chain and commission domain were generated from the
  brief's numbers and passed 52, 31 and 30 tests respectively after small
  fixes.
- **Mechanical refactoring:** moving repeated guards into base classes
  (`FeeStrategy.calculate`, `_upsert` in the Fees repositories, shared commit
  and 422 mapping in the admin routes) with tests unchanged.
- **Test data and test doubles:** fakes for biller adapters, clock, audit log
  and event publisher; the hard-case tests were written as red tests first and
  then made to pass.
- **Documentation:** pattern notes, module cards, ADRs and the event topology
  were drafted from code and corrected against the repository.

**Where AI failed and what we changed**

- **Wrong coverage-gate advice (Habiba, 2026-12-13):** the AI said the CI step
  needed no `--cov-fail-under` flag until Fees merged. `.coveragerc` already
  had `fail_under = 70`, so the step would still fail at 0 % domain coverage.
  Fixed: the CI used `--cov-fail-under=0` explicitly until the first Fees
  merge, then removed it.
- **Import order / lint:** `ruff check` failed with I001 in 5 test files
  because the AI generated imports before the modules existed. Fixed with a
  separate `ruff --fix` commit so the TDD red/green commits stay clean.
- **Async fixtures:** generated sync fixtures for async tests
  (`AssertionError` at setup); fixed with `pytest_asyncio.fixture`.
- **Wallet API shape (Abdallah, 2026-12-15):** the first AI plan returned a
  `WalletResult` wrapper and a `WalletService` class. Rejected: the wallet
  returns the inserted `LedgerEntry` (or a list for paired entries) and uses
  module-level functions, consistent with Identity.
- **Mock servers (Nirmeen, 2026-12-10):** the first generated mocks did not
  follow the agreed mock contract and were kept off the working branch;
  regenerated from `docs/mock-contracts.md`.
- **Reconciliation merge revision (Nirmeen, 2026-12-17):** the proposed merge
  revision was unnecessary after a teammate merged the heads; its PR was
  closed.
- **Wallet top-up and config image (Nirmeen, 2026-12-18):** the deploy
  rehearsal exposed that the app image omitted `config/business.yaml`; the
  Dockerfile now copies `config/`. A failing test exposed that the top-up
  route did not commit; the route now commits before returning.
- **Stale docs:** AI-written docs drifted from the code (for example
  `PAYMENT_FLOW_READY=no`, "Payment not built yet", traceability rows still
  saying "skeleton — skipped" after the code was done). The quality role
  re-checked them against `main` and updated them.

**Lesson.** AI was most reliable when the prompt carried the contract (the
brief, an ADR, a test or a mock-contract section) and the result was checked by
running tests. It failed most often on integration points it could not see:
shared fixture rules, configuration loading, existing naming and cross-module
state. The prompt log, TDD red/green commits and the hard-case tests were the
main controls that caught those failures.

---

## 6. Known limitations and honest status

Documented in `docs/known-issues.md`:

- **NFR-2:** the full payment path measured 7.68 completed payments/s against
  the 100/s target (92.32/s short); the logs show SQLAlchemy connection-pool
  timeouts (pool 5 + overflow 10). The bottleneck is observed and recorded, not
  fixed.
- **`PaymentRefunded`** is published through `EventPublisher` but the broker
  serializer/routing map accepts only `PaymentCompleted`, `PaymentFailed` and
  `PaymentUnknown`; a support-approved refund cannot be delivered as a broker
  event until the registry is extended.
- **No transactional outbox:** events are published after the database commit;
  a crash between commit and publish can lose an event.
- **Internet (NetCo):** the catalog seeds a NETCO "Internet bill" service and
  its tiered fee rule, but there is no NetCo adapter or mock, and the biller
  factory registers only ELECTROCO, AQUACO and TOPUPNET, so internet payment
  is not wired end to end.
- **FR-13:** the automatic 1/5/15-minute re-query loop for `UNKNOWN` payments
  is not implemented (recorded in `docs/module-cards/payment.md` and
  `docs/known-issues.md`); `UNKNOWN` is resolved by late callback, a status
  query, or reconciliation.
- **Deployment:** local self-hosted runner on a laptop; rollback restores
  images only (no migration downgrade); `.env.example` holds development
  credentials only.
- **Windows local tests:** async psycopg needs a Selector event loop on
  Windows; the Linux CI result is the reference.

---

## 7. Repository map for evidence

| Topic | Path |
|---|---|
| Requirements and FR → test traceability | `docs/requirements.md` |
| ADRs | `docs/adr/001-architecture-style.md`, `002-module-communication.md`, `003-data-ownership.md` |
| Module cards | `docs/module-cards/` (fees, fraud, identity, wallet-ledger, payment, notifications, reconciliation) |
| Pattern notes and mapping | `docs/patterns/` (strategy, chain-of-responsibility, observer, state, command, singleton) |
| TDD evidence | `docs/tdd-evidence.md` |
| Prompt log | `docs/prompt-log.md` |
| NFR evidence | `docs/nfr/`, `docs/nfr4-electroco-v2.md`, `docs/nfr/evidence/` |
| Pipeline and deployment | `.github/workflows/ci.yml`, `docs/deployment.md`, `docs/deployment-comparison.md` |
| Demo | `docs/demo-flow.md`, `docs/demo-script.md`, `scripts/demo_flow.py` |
| Event topology | `docs/event-topology.md` |
| Known issues | `docs/known-issues.md` |
