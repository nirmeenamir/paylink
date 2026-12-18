---
id: tdd-evidence
aliases: []
tags: []
---
# TDD evidence

Brief section 4 (Phase 2, item 2): for at least 3 features the commit history must show
**red** (failing test first), **green** (minimal code), **refactor** (cleanup).

Rules for the team:
- Three separate commits per feature, in this order, with the prefixes `test(red):`, `feat(green):`, `refactor:`.
- The red commit must fail locally. Paste the failing output summary below.
- Merge PRs with "Rebase and merge" or "Create a merge commit", never "Squash", so the three commits stay in the history.

| # | Feature | Owner | Red commit | Green commit | Refactor commit |
|---|---------|-------|------------|--------------|-----------------|
| 1 | Fee strategies, promotion and commission | Habiba | `f908a03` | `36c79f6` | `f27745e` |
| 2 | Fraud chain (daily limit, velocity, blocked account) | Habiba | `8ab9394` | `1904907` | `0230480` |
| 3 | Admin edits fees, limits and promotions with audit | Habiba | `6acd830` | `91fa1c5` | `a3c2976` |
| 4 | Identity accounts: security, registration, blocking and routes | Abdallah | `675668d` | `16fed15` | `f3b4264` |
| 5  | Notification service (retry 3 times, then UNDELIVERED; idempotent per event and channel)                | Nirmeen         | `365702d`     | `1ae07c0`     | `27c45e3`     |
| 6 | Commissions table, repository and commission service | Habiba | `7bc1ab1` | `54be3da` | `76802c5` |
| 7 | Fees admin routes (limits, fee rules, promotions) | Habiba | `4c60796` | `df17c60` | `b587d73` |
| 8 | Fees/Fraud public interfaces and real wiring (builders, payment-history adapter) | Habiba | `eef8a27` | `0dd0499` | `40f8431` |
| 9 | NFR-7 configurability: the promotion fee comes from configuration | Habiba | `577f2cd` | `7754c3b` | `6bbb636` |
| 10 | Biller adapter factory (HC8) | Sama | `332c2ff` | `eac2b1b` | `e8476e6` |
| 11 | Seed basic and verified limit_configs rows | Habiba | `6f744c0` | `285e5f5` | `3d87847` |
| 12 | FeeService (fee, quote, commission, limits) | Habiba | `e40f493` | `07447b1` | `736facc` |
| 13 | Fee tables, SQL repositories, level names and migration | Habiba | `3f7fdb5` | `969305e` | `b09740f` |
| 14 | Fraud identity accounts adapter | Habiba | `dfd2a1c` | `29d12c3` | `f72e098` |
| 15 | CommissionService totals and public export (sum_for_payments, build_commission_service) | Habiba | `4a1506c` | `a7b0f09` | `c03f7c1` |
| 16 | Wallet ledger service and routes | Abdallah | `27f7400` | `dac5cd9` | `c9d7227` |
| 17 | Payment domain, services, routes and hard cases | Abdallah | `c785fcf` | `3208774` | `5440ec5` |

## 1. Fee strategies, promotion and commission

- Requirements: FR-16 (fees incl. promotion), FR-17 (agent commission); brief section 2.6.
- Tests: `tests/unit/fees/test_fee_strategies.py`, `test_fee_rule.py`, `test_commission.py` (52 tests).
- Code: `src/fees/domain/` (`strategies.py`, `fee_rule.py`, `commission.py`, `validation.py`).

**Red** (`f908a03`): the three test files were added with no implementation.
Running `pytest tests/unit/fees -q` fails at collection:

```
ModuleNotFoundError: No module named 'src.fees.domain.strategies'
ERROR tests/unit/fees/test_commission.py
ERROR tests/unit/fees/test_fee_rule.py
ERROR tests/unit/fees/test_fee_strategies.py
3 errors
```

**Green** (`36c79f6`): the simplest implementation that passes: `FixedFeeStrategy`,
`PercentageFeeStrategy`, `TieredFeeStrategy`, `FeeRule` (promotion dates, both ends included)
and `calculate_commission`. Result: `52 passed`.

**Refactor** (`f27745e`): behaviour unchanged, tests still `52 passed`.
- The "amount must be positive" check was repeated in three strategies; it now lives once in
  `FeeStrategy.calculate`, and subclasses implement `_fee_for`.
- Repeated checks (non-negative money, rate between 0 and 1) moved to `validation.py`.

Coverage of `src/fees/domain`: 99%.

## 2. Fraud chain

- Requirements: FR-18 (daily limit rejected with a clear reason), FR-19 (more than 5 payments in 60 seconds blocks the account for 10 minutes), FR-21 (blocked accounts cannot pay); brief section 2.6.
- Tests: `tests/unit/fraud/` (31 tests) and the in-memory fakes in `tests/fakes/fraud_ports.py` (they use `FakeClock`, so no test waits for real time).
- Code: `src/fraud/domain/` (`rule.py`, `daily_limit.py`, `velocity.py`, `blocked_account.py`, `chain.py`, `models.py`, `ports.py`, `codes.py`).

**Red** (`8ab9394`): the tests were added with no implementation.
Running `pytest tests/unit/fraud -q` fails at collection:

```
ModuleNotFoundError: No module named 'src.fraud.domain.models'
ERROR tests/unit/fraud/test_blocked_account_rule.py
ERROR tests/unit/fraud/test_daily_limit_rule.py
ERROR tests/unit/fraud/test_fraud_chain.py
ERROR tests/unit/fraud/test_fraud_result.py
ERROR tests/unit/fraud/test_velocity_rule.py
5 errors
```

**Green** (`1904907`): the simplest implementation that passes: a chain of responsibility
(`FraudRule` with `set_next`, `FraudChain`) with `DailyLimitRule`, `VelocityRule` and
`BlockedAccountRule`. Result: `31 passed`.

**Refactor** (`0230480`): behaviour unchanged, tests still `31 passed`.
- Rejection reasons became a named `FraudCode` enum instead of repeated strings.
- `FraudChain` builds its links with `itertools.pairwise`.
- A small follow-up commit (`7750b8d`) only sorted the imports in the test files for the linter.

Coverage of `src/fraud/domain`: about 95%.

## 3. Admin edits fees, limits and promotions with audit

- Requirements: FR-24 (an admin can edit fee and limit values without redeploying), FR-25 (every admin action is written to the audit log).
- Tests: `tests/unit/fees/test_fee_rule_config.py`, `test_fee_admin_limits.py`, `test_fee_admin_rules.py` (38 tests) and the in-memory repositories in `tests/fakes/fees_repos.py`.
- Code: `src/fees/domain/` (`config.py`, `ports.py`, `admin.py`).

**Red** (`6acd830`): the tests were added with no implementation.
Running `pytest tests/unit/fees -q` fails at collection:

```
ModuleNotFoundError: No module named 'src.fees.domain.admin'
ModuleNotFoundError: No module named 'src.fees.domain.config'
ERROR tests/unit/fees/test_fee_admin_limits.py
ERROR tests/unit/fees/test_fee_admin_rules.py
ERROR tests/unit/fees/test_fee_rule_config.py
3 errors
```

**Green** (`91fa1c5`): `FeeRuleConfig` and `LimitConfig` (the stored settings), the ports for storage and
audit, and `FeeAdminService` (`update_limits`, `update_fee_rule`, `set_promotion`, `clear_promotion`).
Invalid values change nothing and are not audited; the audit is written before the change is saved.
Result: `90 passed` (52 existing and 38 new).

**Refactor** (`a3c2976`): behaviour unchanged, tests still `90 passed`.
- The "find the rule or raise NotFound" code was repeated three times; it is now `_rule_for`.
- Writing the audit entry and then saving was repeated; it is now `_save_rule`.
- The limit validation moved into `_validate_limits`.

Coverage: `config.py` 100%, `admin.py` 90%.

## 4. Identity accounts: security, registration, blocking and routes

- Tests: `tests/unit/identity/security_test.py`, `tests/unit/identity/service_test.py`, `tests/unit/identity/router_test.py`.
- Code: `src/identity/` (`security.py`, `service.py`, `routes.py`, `dependency.py`, `schema.py`).

**Red** (`675668d`): unit tests for the identity service and security layer were added while the service operations were unfinished. The red run failed on the unimplemented operations with `NotImplementedError`. The follow-up red commit `a580b72` records all tests in `service_test.py` failing.

**Green** (`16fed15`): the identity service was completed and all identity tests passed. The intermediate commit `9431216` first made the registration tests pass. After the routes were finished, `docs/prompt-log.md` records 92 identity tests passing.

**Refactor** (`f3b4264`): labelled `feat/identity(refactor)`. Adds audit logging to both the block and unblock services, including the audit entry, actor and supplied reason, with updated service tests.

## 5. Notification service

- Requirements: FR-22 (SMS and push on completion and failure), FR-23 (failed notifications retried 3 times, then undelivered); brief section 2.6 and hard case 5.
- Tests: `tests/unit/notifications/test_notification_service.py` (15 tests) and the fakes in `tests/fakes/notifications.py` (no test waits for real time: the sleep is injected).
- Code: `src/notifications/service.py`.

**Red** (`365702d`): the tests and fakes were added with no implementation.
Running `pytest tests/unit/notifications/test_notification_service.py -q` fails at collection:

```
ModuleNotFoundError: No module named 'src.notifications.service'
ERROR tests/unit/notifications/test_notification_service.py
1 error
```

**Green** (`1ae07c0`): the simplest implementation that passes: `NotificationService.handle` sends one notification per channel (SMS, push, email), creates one record per (event_id, channel), retries a failed send (1 attempt + 3 retries, delays 1, 2 and 4 seconds), then marks it `UNDELIVERED`. `handle` never raises, so a notification failure cannot affect the payment. Result: `15 passed`.

**Refactor** (`27c45e3`): behaviour unchanged, tests still `15 passed`.
- The retry loop moved into `_send_with_retries`.
- The delay choice moved into `_delay_before_retry`.
- The channel order became the constant `DELIVERY_ORDER`.


## 6. Commissions table, repository and commission service

- Requirements: FR-17 (agent commission on a completed agent payment), US-17 acceptance criteria 2 and 3; ER diagram `commissions` row; ADR-003 (Fees owns `commissions`, Wallet writes the ledger entry).
- Tests: `tests/unit/fees/test_commission_model.py`, `test_commission_repository.py`, `test_commission_service.py`, `tests/unit/test_commissions_migration.py` (25 tests) and the in-memory fake `InMemoryCommissionRepository` in `tests/fakes/fees_repos.py`.
- Code: `src/fees/domain/commission.py` (`CommissionService`), `src/fees/domain/config.py` (`CommissionConfig`), `src/fees/domain/ports.py` (`CommissionRepository`), `src/fees/models.py` (`CommissionModel`), `src/fees/repository.py` (`SqlCommissionRepository`), migration `alembic/versions/20261216_1700_a1b2c3d4e5f6_add_commissions.py`.

**Red** (`7bc1ab1`): the four test files and the fake were added with no implementation.
Running `pytest tests/unit/fees/test_commission_model.py tests/unit/fees/test_commission_repository.py tests/unit/fees/test_commission_service.py tests/unit/test_commissions_migration.py -q` fails at collection:

```
ImportError: cannot import name 'CommissionModel' from 'src.fees.models'
ImportError: cannot import name 'CommissionConfig' from 'src.fees.domain.config'
ImportError: cannot import name 'CommissionService' from 'src.fees.domain.commission'
ERROR tests/unit/fees/test_commission_model.py
ERROR tests/unit/fees/test_commission_repository.py
ERROR tests/unit/fees/test_commission_service.py
ERROR tests/unit/test_commissions_migration.py
4 errors
```

**Green** (`54be3da`): the simplest implementation that passes: `CommissionModel` (`payment_id` UNIQUE FK to `payments`, `agent_id` FK to `users`, `amount` NUMERIC(18,2), `rate` NUMERIC(5,4), CHECK `amount >= 0` and `0 <= rate <= 1`), the migration with `down_revision = 80b611d57904` (still one Alembic head), `SqlCommissionRepository` (`get_by_payment`, `save`) and `CommissionService.record(payment_id, agent_id, fee)` that computes `fee * rate` and returns the existing row when the payment already has a commission (idempotent, US-17). Result: `168 passed` in `tests/unit/fees` + the migration test.

**Refactor** (`76802c5`): behaviour unchanged, tests still `168 passed`.
- `CommissionModel.apply(config)` added, following `FeeRuleModel.apply` and `LimitConfigModel.apply`.
- `SqlCommissionRepository.save` now uses the shared `_upsert` helper instead of copying the fields by hand.

Coverage of `src/fees/domain`: `commission.py` 100%, `config.py` 100%; overall domain coverage 95.92% (gate 70%).
## 7. Fees admin routes (limits, fee rules, promotions)

- Requirements: FR-24 (an admin can edit fee and limit values without redeploying), US-24 acceptance criteria 1–3; FR-25 (every admin action is audited, already done inside `FeeAdminService`).
- Tests: `tests/unit/fees/test_fees_routes.py` (12 tests) — auth (401/403), limits, fee rule, promotion set/clear, 422 on invalid values, 404 on unknown service, the request-validation path, and that `/main` registers the routes.
- Code: `src/fees/routes.py` (`fees_router`, `get_fee_admin_service`), `src/fees/schema.py`, `src/main.py` (`include_router(fees_router)`).

**Red** (`4c60796`): the test file was added with no routes module.
Running `pytest tests/unit/fees/test_fees_routes.py -q` fails at collection:

```
ModuleNotFoundError: No module named 'src.fees.routes'
ERROR tests/unit/fees/test_fees_routes.py
1 error
```

**Green** (`df17c60`): the endpoints under `/admin/fees`, all guarded by `CurrentAdmin` (admin JWT): `PATCH /admin/fees/limits/{verification_level}`, `PATCH /admin/fees/services/{service_id}/rule`, `PUT` and `DELETE /admin/fees/services/{service_id}/promotion`. Each calls `FeeAdminService` (which audits first and saves), maps `ValueError` to 422 and commits only on success; `get_fee_admin_service` is a dependency so the service can be replaced in tests. `main.py` includes the router. Result: `12 passed`.

**Refactor** (`b587d73`): behaviour unchanged, tests still `12 passed`.
- The repeated `try/except ValueError` + `commit()` block in the four endpoints moved into `_apply(db, operation)`.

Smoke test against a real SQLite session (no overrides): `PATCH /admin/fees/limits/basic` returns 200, writes `limit_config.updated` to `audit_logs` with the admin id and old/new values, and the stored row is updated. Coverage of `src/fees/domain` unchanged; full unit suite `918 passed`, `ruff check .` clean.

## 8. Fees/Fraud public interfaces and real wiring

- Requirements: ADR-003 (other modules get data through the owner's public interface, never its tables), ADR-002 (the money path calls Fraud and Fees directly inside one transaction); FR-16, FR-17, FR-18, FR-19, FR-21.
- Tests: `tests/unit/fees/test_fees_exports.py`, `tests/unit/fees/test_fee_wiring.py`, `tests/unit/fraud/test_fraud_exports.py`, `tests/unit/fraud/test_fraud_wiring.py` (13 tests, in-memory SQLite).
- Code: `src/fees/__init__.py` (public names), `src/fees/factory.py` (`build_fee_service`), `src/fraud/__init__.py` (public names), `src/fraud/factory.py` (`build_fraud_chain`), `src/fraud/adapters/payment.py` (`SqlPaymentHistory`).

**Red** (`eef8a27`): the four test files were added with no exports, builders or adapter.
Running those four files fails at collection and on the interface names:

```
ImportError: cannot import name 'FeeService' from 'src.fees'
ImportError: cannot import name 'FraudChain' from 'src.fraud'
2 errors during collection
tests/unit/fees/test_fees_exports.py::test_the_public_interface_names_are_exported FAILED
tests/unit/fraud/test_fraud_exports.py::test_the_public_interface_names_are_exported FAILED
5 failed
```

**Green** (`0dd0499`): `src/fees/__init__.py` exports `FeeService`, `FeeAdminService`, `FeeQuote`, `FeeRule`, `FeeRuleConfig`, `LimitConfig`, `calculate_commission` and `build_fee_service`; `build_fee_service(db)` wires `FeeService` to the SQL repositories with the commission rate from `config/business.yaml`. `src/fraud/__init__.py` exports `FraudChain`, `FraudRequest`, `FraudResult`, `FraudCode`, `FraudRule`, the three rules, the three ports and `build_fraud_chain`; `build_fraud_chain(db, clock)` wires `DailyLimitRule` (limits from `build_fee_service`), `VelocityRule` and `BlockedAccountRule` (Identity) with the numbers from `get_business_config().fraud`, and `SqlPaymentHistory` calls Payment's public `total_paid_on` and `count_since`. Result: `13 passed`.

**Refactor** (`40f8431`): behaviour unchanged, tests still `13 passed`.
- The repeated `User(...)` setup in `test_fraud_wiring.py` moved into one `add_customer` helper.

**Fix** (`c9ee35d`): the async `seeded` fixture in `test_fee_wiring.py` used `@pytest.fixture`; it became `@pytest_asyncio.fixture` so pytest-asyncio handles it (the CI had 2 setup errors).

Full unit suite: `919 passed`; coverage of `src/*/domain` 96.04% (gate 70%); `ruff check .` clean.





## 9. NFR-7 configurability: the promotion fee comes from configuration

- Requirements: NFR-7 Configurability (business rules from configuration, 0 hard-coded values); FR-16 acceptance criterion 3 (promotion fee).
- Tests: `tests/unit/fees/test_nfr7_configurability.py`, `tests/unit/fraud/test_nfr7_configurability.py`, `tests/unit/test_nfr7_biller_timeout.py` (4 tests).
- Code: `src/fees/domain/fee_rule.py`, `src/fees/domain/config.py`, `src/fees/domain/service.py`, `src/fees/domain/validation.py`, `src/fees/factory.py`.

**Red** (`577f2cd`): the three test files were added before the code. Three tests pass on the existing configuration (commission rate, biller timeout, velocity settings); one fails because `FeeRule.calculate` returns `Money.zero()` and ignores `fees.promotion_fee` from `config/business.yaml`:

```
AssertionError: assert Money('0.00') == Money('1.50')
tests/unit/fees/test_nfr7_configurability.py::test_changing_the_promotion_fee_config_changes_the_fee_in_a_promotion
1 failed, 3 passed
```

**Green** (`7754c3b`): `FeeRule` takes a `promotion_fee` (default zero), `FeeRuleConfig.to_rule(promotion_fee=...)` passes it, `FeeService` receives it, and `build_fee_service` reads `fees.promotion_fee` from the business configuration. Result: `4 passed`.

**Refactor** (`6bbb636`): behaviour unchanged, tests still `4 passed`.
- The repeated `Money.zero() if value is None else value` moved into `validation.zero_or`.

Full unit suite: `960 passed`; coverage of `src/*/domain` 95.95% (gate 70%); `ruff check .` clean.




## 10. Biller adapter factory (HC8)

- Requirements: FR-15 (more than one biller), hard case 8 (a new biller changes only the integration and configuration); ADR-001.
- Tests: `tests/unit/test_biller_factory.py` (14 tests).
- Code: `src/biller_integration/factory.py`, and `BillerAdapterProvider` in `src/payment/ports/biller.py`.

**Red** (`332c2ff`): the test file was added with no implementation.
Running `pytest tests/unit/test_biller_factory.py -q` fails at collection:

```
ModuleNotFoundError: No module named 'src.biller_integration.factory'
ERROR tests/unit/test_biller_factory.py
1 error
```

**Green** (`eac2b1b`): the simplest factory: a registry of builders by biller code, the default builders for ElectroCo, AquaCo and TopUpNet, `BillerNotSupportedError` and the `BillerAdapterProvider` port. Result: `14 passed`.

**Refactor** (`e8476e6`): behaviour unchanged, tests still `14 passed`. Each live adapter is built in its own small function and listed in one table (`_LIVE_BILLERS`), so a new live biller is one function and one row.

## 11. Seed the basic and verified limit_configs rows

- Requirements: FR-24 (US-24 AC1: the admin can change the daily limit for basic and verified accounts; the rows must exist first), FR-16 and FR-18 (limits read by Fees and Fraud); brief section 2.6 (5,000 EGP for basic, 30,000 EGP for verified, 5 EGP minimum and 10,000 EGP maximum single payment); ADR-003 (Fees owns `limit_configs`).
- Tests: `tests/unit/test_seed_limit_configs_migration.py` (3 tests).
- Code: `alembic/versions/20261217_1600_7c2e4f9a1b3d_seed_limit_configs.py`.

**Red** (`6f744c0`): the migration test was added before the migration existed. Running `pytest tests/unit/test_seed_limit_configs_migration.py -q` fails because there is no `*_seed_limit_configs.py` migration:

```
AssertionError: expected one migration file named *_seed_limit_configs.py
assert 0 == 1
3 failed
```

**Green** (`285e5f5`): the data migration inserts the two rows (`basic`: 5000/5/10000 and `verified`: 30000/5/10000) and its downgrade removes them. Result: `3 passed`.

**Refactor** (`3d87847`): behaviour unchanged, tests still `3 passed`.
- The two rows moved into `_SEEDED_LIMITS` and the table definition moved into `_limit_configs_table()`, shared by `upgrade` and `downgrade`; the downgrade now deletes the seeded ids instead of matching on `verification_level`.

Full unit suite: `963 passed`; `ruff check .` clean.


## 12. FeeService: fees, quotes, commission and limits

- Requirements: FR-16 (fee calculation and promotion), FR-8 (quote: amount, fee and total), FR-17 (commission calculation), FR-18 (limits read by Fraud); brief section 2.6.
- Tests: `tests/unit/fees/test_fee_service.py` (17 tests) and the in-memory repositories and fakes in `tests/fakes/`.
- Code: `src/fees/domain/service.py` (`FeeService`, `FeeQuote`), later `src/fees/domain/lookup.py`.

**Red** (`e40f493`): the test file was added with no implementation. Running `pytest tests/unit/fees/test_fee_service.py -q` fails at collection:

```
ModuleNotFoundError: No module named 'src.fees.domain.service'
ERROR tests/unit/fees/test_fee_service.py
1 error
```

**Green** (`07447b1`): `FeeService.calculate_fee`, `quote`, `calculate_commission`, `limits_for` and `daily_limit_for`, raising `NotFoundError` for an unknown service or level. Result: `17 passed`.

**Refactor** (`736facc`): behaviour unchanged, tests still `17 passed`.
- The repeated "find the stored setting or raise `NotFoundError`" lookups moved into `require_fee_rule` and `require_limits` in `src/fees/domain/lookup.py`, shared by `FeeService` and `FeeAdminService`.

## 13. Fee tables, SQL repositories, level names and migration

- Requirements: FR-16, FR-17 and FR-24 (rules and limits stored in the database); ADR-003 (Fees owns `fee_rules` and `limit_configs`); ER diagram tables `fee_rules` and `limit_configs`.
- Tests: `tests/unit/fees/conftest.py`, `tests/unit/fees/test_fee_models.py`, `tests/unit/fees/test_fee_repositories.py`, `tests/unit/fees/test_limit_level_names.py`, `tests/unit/test_fees_migration.py` (39 tests).
- Code: `src/fees/models.py` (`FeeRuleModel`, `LimitConfigModel`), `src/fees/repository.py` (`SqlFeeRuleRepository`, `SqlLimitConfigRepository`), `alembic/versions/20261215_2135_c15401fc50c9_add_fee_tables.py`, and the level-name normalization in `src/fees/domain/lookup.py` and `src/fees/domain/admin.py`.

**Red** (`3f7fdb5`): the tests were added before the tables, repositories and migration. Running the four test files fails at collection:

```
ModuleNotFoundError: No module named 'src.fees.models'
ERROR tests/unit/fees/test_fee_models.py
ERROR tests/unit/fees/test_fee_repositories.py
ERROR tests/unit/test_fees_migration.py
3 errors
```

**Green** (`969305e`): the two tables, their SQL repositories, the migration and case-insensitive level lookups. Result: `39 passed`.

**Refactor** (`b09740f`): behaviour unchanged, tests still `39 passed`.
- The repeated save-or-update code in `SqlFeeRuleRepository` and `SqlLimitConfigRepository` moved into `_upsert` in `src/fees/repository.py`.

## 14. Fraud identity accounts adapter

- Requirements: FR-19 and FR-21 (blocked accounts and the temporary block after too many payments); ADR-003 (Fraud owns no tables; it reads account state through Identity's public interface).
- Tests: `tests/unit/fraud/conftest.py`, `tests/unit/fraud/test_identity_account_directory.py` (12 tests).
- Code: `src/fraud/adapters/identity.py` (`IdentityAccountDirectory`).

**Red** (`dfd2a1c`): the tests were added with no adapter. Running `pytest tests/unit/fraud/test_identity_account_directory.py -q` fails at collection:

```
ModuleNotFoundError: No module named 'src.fraud.adapters'
ERROR tests/unit/fraud/test_identity_account_directory.py
1 error
```

**Green** (`29d12c3`): `IdentityAccountDirectory` implements the `AccountDirectory` port: `is_blocked` delegates to `identity.is_blocked` at the requested moment; `block_temporarily` ignores an already-over block, shortens the reason to 255 characters, calls `identity.block_user` with no actor, and keeps an existing block on `ConflictError`. Result: `12 passed`.

**Refactor** (`f72e098`): behaviour unchanged, tests still `12 passed`.
- User-id parsing moved into `_as_uuid`, shared by both methods, with a clear error for a non-UUID id.

## 15. CommissionService totals and public export

- Requirements: FR-17 (agent commission), FR-28 (daily totals need commissions paid) and ADR-003 (Fees owns `commissions`; other modules use the public interface).
- Tests: `tests/unit/fees/test_commission_service.py`, `tests/unit/fees/test_commission_repository.py`, `tests/unit/fees/test_fees_exports.py`, `tests/unit/fees/test_fee_wiring.py` (+7 tests).
- Code: `src/fees/domain/ports.py`, `src/fees/domain/commission.py`, `src/fees/repository.py`, `src/fees/factory.py`, `src/fees/__init__.py`.

**Red** (`4a1506c`): the tests were added before the interface. Running the four files fails to collect because `CommissionService` and `build_commission_service` are not exported from `src.fees`:

```
ImportError: cannot import name 'CommissionService' from 'src.fees'
ERROR tests/unit/fees/test_fee_wiring.py
1 error
```

**Green** (`a7b0f09`): `CommissionRepository.sum_for_payments(payment_ids)`, `CommissionService.total_for_payments(payment_ids)` (zero for no ids), `SqlCommissionRepository.sum_for_payments` (SQL sum over the owned `commissions` table), `build_commission_service(db)` reading `commission.rate` from the business configuration, and the public exports. Result: `22 passed` in the four files, `194 passed` in `tests/unit/fees`.

**Refactor** (`c03f7c1`): behaviour unchanged, tests still `194 passed`.
- The empty-list check stayed in `CommissionService.total_for_payments` only; the SQL repository sums the given ids.

Full unit suite: `1233 passed, 1 skipped`; `ruff check .` clean.

## 16. Wallet ledger service and routes

- Tests: `tests/unit/wallet/conftest.py`, `tests/unit/wallet/test_service.py`, `tests/unit/wallet/test_routes.py`.
- Code: `src/wallet/models.py`, `src/wallet/service.py`, `src/wallet/routes.py`, `src/wallet/schema.py`.

**Red** (`27f7400`): the wallet service tests were added before the service implementation. Running them produced 43 expected failures, all raised as `NotImplementedError` by the wallet service stubs.

**Green** (`dac5cd9`): implemented the wallet service functions, including wallet creation, balances, top-up, hold, release, charge, commission, refund, and ledger-entry handling. Result: 43 wallet tests passed; full suite: 738 passed, 9 skipped, 1 xfailed.

**Refactor** (`c9d7227`): labelled `refactor(wallet-ledger)`. Adds top-up audit logging, commits the top-up transaction in the wallet route, adds `list_entries_for_payment`, and adds route and service tests. Recorded Phase 1 result: `ruff check .` clean; 1223 unit tests passed, 1 skipped, 77 deselected.

## 17. Payment domain, services, routes and hard cases

- Tests: `tests/unit/payment/`, `tests/fakes/payment.py`, `tests/hard_cases/`, `tests/integration/test_nfr5_auditability.py`.
- Code: `src/payment/domain/`, `src/payment/repository.py`, `src/payment/services/`, `src/payment/routes.py`, `src/payment/schema.py`.

**Red** (`c785fcf`): added the payment domain, repository, service, route and hard-case tests with no implementation. Recorded result: payment unit suite 75 failed / 45 passed; hard cases HC1–HC4 and HC6 had 5 failures. All failures were from the intentional `NotImplementedError` stubs.

**Green** (`3208774`): all unit tests of payment pass. Earlier `a8dc647` made the domain and two services pass; `d800c4b`, `92d9d8f` and `eecea8e` completed the remaining hard-case and CI fixes. `docs/prompt-log.md` also records 12 refund service tests passing after the refund implementation.

**Refactor** (`5440ec5`): `refactor(payment): Fix Auditability gap for NFR-5`. Completes audit actor/reason coverage in initiation, callback and failed-release flows; persists commissions through the public Fees `CommissionService.record` interface; implements FR-20 support payment search and FR-28 daily totals reporting; removes the duplicate wallet router mount; and adds unit tests plus `tests/integration/test_nfr5_auditability.py`. Result: `ruff check .` clean; NFR-7 scan clean; 1258 unit tests passed, 85 deselected; 3 targeted integration tests passed.
