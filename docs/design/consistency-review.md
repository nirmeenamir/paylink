---
id: consistency-review
aliases: []
tags: []
---
# PayLink — Class, ER, Use Case & Sequence Diagram Consistency Review

**Phase 1 · Design**  
**Sources:** `docs/design/class.puml`, `docs/design/er.puml`, `docs/design/usecase.puml`, `docs/design/state.puml`, `docs/design/sequence-payment.puml`, `docs/design/sequence-refund.puml`, `PayLink_Team_Naming_Dictionary_FINAL.md` (§01–§07, §10), Student Brief §2.2–§2.7.  
**Supplementary:** `docs/design/domain-class.puml` (simplified Phase-1 class view for TA marking; `class.puml` is the detailed implementation model used for schema checks).

## 1. Purpose and method

This review checks that the logical domain model (class diagram), the physical data model (ER diagram), the use-case model and the two behaviour models (Pay Bill and Refund Failed Payment sequences) describe the same system. The diagrams were compared name-by-name and field-by-field. Dimensions verified:

1. State / enum names
2. Classes ↔ tables
3. Fields
4. Relationships / multiplicities
5. Held balance represented through ledger entries
6. Sequence lifelines ↔ model elements (actor, service, external system, persisted class)
7. Sequence states / events ↔ `state.puml` / Dictionary §06
8. Sequence ledger writes ↔ `LedgerEntry` fields and buckets
9. Use-case names, actors and relationships ↔ Dictionary §01–§02 and requirements FR-1–FR-28

All six canonical PlantUML sources were rendered to confirm they are valid; the supplementary `domain-class.puml` also renders.

## 2. Result summary

| Check | Result |
|---|---|
| Persisted classes vs tables | 17 ↔ 17 (1:1) |
| Enum / state names | Match |
| Field names | Match (types are logical → physical) |
| Relationships / multiplicities | Match, including dictionary `0..1` exceptions |
| Held balance via ledger entries | Correct (no balance columns on wallet) |
| Sequence lifelines ↔ class/ER elements | Match, intentional service/external mappings documented (§9) |
| Pay Bill sequence states/events | Match `state.puml` / Dictionary §06 (§10) |
| Refund sequence states/events | Match `state.puml` / Dictionary §06 (§11) |
| Canonical use cases | 18/18 present with exact names (§12) |
| Use-case actors | 6/6 mapped; human actors are `User` roles (§12) |
| Use-case relationships | Match Dictionary §02 after removing non-canonical internal use cases (§12) |
| Use-case ↔ model / sequence / FR mapping | Documented (§12) |
| Supplementary simplified class view | `domain-class.puml` intentionally simplified for TA; `class.puml` remains the detailed implementation model (§8) |
| **Verdict** | **PASS** — only intentional mappings remain (see §8, §9, §12) |

## 3. State and enum name verification

`class.puml` uses `<<enumeration>>` blocks; `er.puml` uses native PostgreSQL enum types (Option B) except `BillerCode`.

| Class enum | Values | ER type | Status |
|---|---|---|---|
| `UserRole` | CUSTOMER, AGENT, ADMIN, SUPPORT | `user_role` | Match |
| `VerificationLevel` | BASIC, VERIFIED | `verification_level` | Match |
| `LedgerEntryType` | TOPUP, HOLD, HOLD_RELEASE, CHARGE, FEE_INCOME, COMMISSION, REFUND | `ledger_entry_type` | Match |
| `LedgerBucket` | AVAILABLE, HELD | `ledger_bucket` | Match |
| `PaymentStatus` | INITIATED, FUNDS_HELD, SENT_TO_BILLER, COMPLETED, FAILED, UNKNOWN, REJECTED, REFUNDED | `payment_status` | Match (all 8) |
| `FeeType` | FIXED, PERCENTAGE, TIERED | `fee_type` | Match |
| `NotificationChannel` | SMS, EMAIL, PUSH | `notification_channel` | Match |
| `NotificationStatus` | PENDING, SENT, UNDELIVERED | `notification_status` | Match |
| `BillerCode` | ELECTROCO, AQUACO, TOPUPNET, NETCO | `billers.code varchar` | Intentional (§8) |

**State pattern:** the abstract `PaymentState` class and its 8 subclasses (`InitiatedState`, `FundsHeldState`, `SentToBillerState`, `CompletedState`, `FailedState`, `UnknownState`, `RejectedState`, `RefundedState`) are behavior classes, not tables. Their 8 names match the 8 `PaymentStatus` values. Only the enum is persisted (`payments.state`).

## 4. Class ↔ table coverage

| Module | Persisted class | Table |
|---|---|---|
| accounts_wallet | `User` | `users` |
| accounts_wallet | `Wallet` | `wallets` |
| accounts_wallet | `LedgerEntry` | `ledger_entries` |
| biller_catalog | `Biller` | `billers` |
| biller_catalog | `BillerService` | `biller_services` |
| biller_catalog | `ServiceField` | `service_fields` |
| payment_processing | `Payment` | `payments` |
| payment_processing | `PaymentStatusHistory` | `payment_status_history` |
| payment_processing | `IdempotencyRecord` | `idempotency_records` |
| fees_commissions | `FeeRule` | `fee_rules` |
| fees_commissions | `LimitConfig` | `limit_configs` |
| fees_commissions | `Commission` | `commissions` |
| notifications | `Notification` | `notifications` |
| reconciliation | `SettlementRecord` | `settlement_records` |
| reconciliation | `ReconciliationReport` | `reconciliation_reports` |
| reconciliation | `ReconciliationDifference` | `reconciliation_differences` |
| shared | `AuditLog` | `audit_logs` |

**Non-persisted classes correctly absent from the ER:** `BillerAdapter` + `ElectroCoAdapter`, `AquaCoAdapter`, `TopUpNetAdapter`, `NetCoAdapter`; `PaymentState` + its 8 subclasses; `FraudRule` + `DailyLimitRule`, `VelocityRule`, `BlockedAccountRule`; `FraudChain`.

## 5. Field verification

**Method:** every persisted class field was checked against its table columns. Names are identical; only the logical→physical type mapping differs:

`UUID → uuid`, `Decimal → decimal(18,2)`, `str → varchar(n)`, `bool → boolean`, `datetime → timestamptz`, `date → date`, `json → jsonb`.

**Field parity (name-for-name):**

| Class → table | Fields verified |
|---|---|
| `User` → `users` | id, full_name, phone, email, role, verification_level, is_blocked, blocked_until, created_at |
| `Wallet` → `wallets` | id, user_id, currency (+ derived balances, see §7) |
| `LedgerEntry` → `ledger_entries` | id, wallet_id, payment_id, entry_type, bucket, amount, description, created_at |
| `Biller` → `billers` | id, code, name, is_active, protocol |
| `BillerService` → `biller_services` | id, biller_id, name, min_amount, max_amount, is_active |
| `ServiceField` → `service_fields` | id, service_id, field_name, field_label, is_required |
| `Payment` → `payments` | id, reference, idempotency_key, customer_id, agent_id, service_id, bill_reference, amount, fee_amount, total_amount, state, biller_transaction_id, failure_reason, created_at, updated_at |
| `PaymentStatusHistory` → `payment_status_history` | id, payment_id, from_state, to_state, event, created_at |
| `IdempotencyRecord` → `idempotency_records` | id, idempotency_key, payment_id, response_snapshot |
| `FeeRule` → `fee_rules` | id, service_id, fee_type, fixed_amount, percentage, min_fee, tier_threshold, tier_low_fee, tier_high_fee, promo_start, promo_end |
| `LimitConfig` → `limit_configs` | id, verification_level, daily_limit, min_payment, max_payment |
| `Commission` → `commissions` | id, payment_id, agent_id, amount, rate |
| `Notification` → `notifications` | id, user_id, payment_id, channel, template, status, attempts, created_at |
| `SettlementRecord` → `settlement_records` | id, biller_id, biller_transaction_id, amount, settlement_date |
| `ReconciliationReport` → `reconciliation_reports` | id, report_date, matched_count, difference_count |
| `ReconciliationDifference` → `reconciliation_differences` | id, report_id, payment_id, biller_transaction_id, difference_type, details |
| `AuditLog` → `audit_logs` | id, actor_id, action, entity_type, entity_id, reason, created_at |

**Nullable foreign keys** (columns without `NOT NULL`): `ledger_entries.payment_id`, `payments.agent_id`, `reconciliation_differences.payment_id`, `audit_logs.actor_id`.

**Unique constraints** — identical set in both diagrams (`UNIQUE_CONSTRAINTS` note vs `<<UQ>>` markers):

`users.phone`, `wallets.user_id`, `billers.code`, `payments.reference`, `payments.idempotency_key`, `idempotency_records.idempotency_key`, `idempotency_records.payment_id`, `limit_configs.verification_level`, `commissions.payment_id`.

`users.email` is intentionally **not** unique in either diagram (team decision).

## 6. Relationship verification

Multiplicities are written left : right. Both diagrams agree on every link.

| Relationship | Class diagram | ER diagram | Status |
|---|---|---|---|
| User – Wallet | 1 : 1 | 1 : 1 | Match |
| Wallet – LedgerEntry | 1 : 0..* | 1 : 0..* | Match |
| Biller – BillerService | 1 : 1..* | 1 : 1..* | Match |
| BillerService – ServiceField | 1 : 0..* | 1 : 0..* | Match |
| BillerService – FeeRule | 1 : 0..* | 1 : 0..* | Match |
| User – Payment (customer) | 1 : 0..* | 1 : 0..* | Match |
| User – Payment (agent) | 0..1 : 0..* | 0..1 : 0..* | Match |
| BillerService – Payment | 1 : 0..* | 1 : 0..* | Match |
| Payment – LedgerEntry | 1 : 0..* | 1 : 0..* | Match |
| Payment – PaymentStatusHistory | 1 : 0..* | 1 : 0..* | Match |
| Payment – Notification | 1 : 0..* | 1 : 0..* | Match |
| Payment – Commission | 1 : 0..1 | 1 : 0..1 | Match |
| Payment – IdempotencyRecord | 1 : 1 | 1 : 1 | Match |
| Payment – ReconciliationDifference | 1 : 0..* | 1 : 0..* | Match |
| User – Notification | 1 : 0..* | 1 : 0..* | Match |
| User – Commission | 1 : 0..* | 1 : 0..* | Match |
| User – AuditLog | 1 : 0..* | 1 : 0..* | Match |
| Biller – SettlementRecord | 1 : 0..* | 1 : 0..* | Match |
| ReconciliationReport – ReconciliationDifference | 1 : 0..* | 1 : 0..* | Match |

**Rules applied:**
- The two dictionary-defined optional ends stay `0..1`: agent (`User 0..1 – Payment 0..*`) and commission (`Payment 1 – Commission 0..1`).
- System-related nullable FKs are modelled as `1 → 0..*` on the parent side per the dictionary, even though the column is nullable (`ledger_entries.payment_id`, `reconciliation_differences.payment_id`, `audit_logs.actor_id`).

## 7. Held balance through ledger entries

**Confirmed in both diagrams:**
- `class.puml`: `Wallet` exposes derived `/available_balance` and `/held_balance`; it does **not** store them as fields.
- `er.puml`: `wallets` has only `id`, `user_id`, `currency` — **no** balance columns.

Held balance is derived from the ledger:

```
held_balance      = SUM(ledger_entries.amount WHERE bucket = HELD)
available_balance = SUM(ledger_entries.amount WHERE bucket = AVAILABLE)
```

Both diagrams carry the columns needed for this: `LedgerEntry` / `ledger_entries` have `entry_type`, `bucket` (`LedgerBucket = AVAILABLE | HELD`) and signed `amount` (`Decimal` / `decimal(18,2)`).

Signed-entry semantics (Dictionary §10), consistent in both models:

| Entry type | Effect |
|---|---|
| `HOLD` | AVAILABLE −, HELD + |
| `HOLD_RELEASE` | HELD −, AVAILABLE + |
| `CHARGE` | HELD − |
| `TOPUP` | AVAILABLE + |
| `FEE_INCOME`, `COMMISSION`, `REFUND` | recorded as their own ledger entries |

Balances are never overwritten directly; they are always the sum of ledger entries. This matches the dictionary rule "a balance is the sum of its ledger entries".

## 8. Intentional mappings and decisions

| Item | Class diagram | ER diagram | Reason |
|---|---|---|---|
| Enums | `<<enumeration>>` types | Native PostgreSQL enum types | Option B; compact schema, DB-validated |
| `BillerCode` | enum | `billers.code varchar` | Billers are dynamic (add via config, §10 / FR-6) |
| Wallet balances | derived attributes | no columns | Ledger-derived balances |
| Pattern classes | present (Adapter/State/Fraud) | absent | Behaviour only, not persisted |
| `PaymentStatus` vs `PaymentState` | enum vs abstract class | enum type only | Enum persisted; State classes are the pattern |
| Nullable system FKs | logical `1 → 0..*` | same | Dictionary multiplicity; nullability shown at column level |
| Sequence lifelines (`Customer`, `MobileApp`, `*Controller`, `*Service`, `Ledger`, `SmsProvider`, `MockBiller`) | absent | absent | Actor roles, application services and external systems, not persisted classes |
| `AuditLog.record`, `Ledger.*_atomic`, `PaymentService.transition` | not listed as class methods | n/a | Service-layer behaviour over the persisted model |
| Fee income ledger entry | `LedgerEntry` (`FEE_INCOME`) | `ledger_entries.wallet_id` NOT NULL | Recorded as HELD −fee on the customer wallet, so no revenue-wallet table is needed |

**Simplified class view for TA marking:** `docs/design/domain-class.puml` is retained as the simpler Phase-1 class view requested by the TA. It intentionally omits implementation details (idempotency records, audit log, fraud/state/adapter classes, foreign keys and service-layer methods). `class.puml` remains the detailed implementation model used for the field-level and schema-level checks in this review.

## 9. Sequence review method and lifeline mapping

Both sequence sources were read line-by-line, and every lifeline, message, state/event, field, enum value and ledger write was checked against `class.puml`, `er.puml`, `state.puml` and the dictionary. Rules applied:

- A lifeline is one of: an actor/role (`Customer`), an external system (`MobileApp`, `MockBiller`, `SmsProvider`), an application service (`PaymentController`, `PaymentService`, `FeeService`, `WalletService`, `NotificationService`, `Ledger`), or a modelled class/interface (`BillerAdapter`, `FraudChain`, `AuditLog`). Only persisted classes have tables.
- Participant order follows Dictionary §07; a diagram may omit irrelevant lifelines but must preserve the relative order.
- Every state label is CamelCase; persisted enum values are UPPER_SNAKE_CASE; only the 9 transitions of Dictionary §06 appear.
- Ledger writes must supply the `LedgerEntry` fields (`wallet_id`, `payment_id`, `entry_type`, `bucket`, signed `amount`, `description`, `created_at`).

| Lifeline | Model element | Kind | Persisted representation |
|---|---|---|---|
| `Customer` | `User` role `CUSTOMER` | actor / role | `users` (role column) |
| `MobileApp` | client | external | none |
| `PaymentController` | REST / API layer | application service | none |
| `PaymentService` | payment orchestration | application service | none |
| `FeeService` | `FeeRule` + `LimitConfig` | application service | `fee_rules`, `limit_configs` via class |
| `FraudChain` | `FraudChain` + `FraudRule` subclasses | class + behaviour | none |
| `WalletService` | `Wallet` | application service | `wallets` + `ledger_entries` |
| `Ledger` | `LedgerEntry` | service / record writer | `ledger_entries` |
| `BillerAdapter` | `BillerAdapter` | interface | none |
| `MockBiller` | mock biller server | external | none |
| `NotificationService` | `Notification` | application service | `notifications` |
| `SmsProvider` | SMS gateway | external | none |
| `AuditLog` | `AuditLog` | class | `audit_logs` |

## 10. Pay Bill sequence verification

**Source:** `docs/design/sequence-payment.puml` (13 lifelines, Dictionary §07 order).

**Transitions used (all match `state.puml`, Dictionary §06):**

| Event | Transition | Result |
|---|---|---|
| `fraud_failed_or_insufficient_funds` | Initiated → Rejected | Match |
| `fraud_passed_and_funds_ok` | Initiated → FundsHeld | Match (only after the atomic hold succeeds) |
| `request_sent` | FundsHeld → SentToBiller | Match |
| `biller_confirmed` | SentToBiller → Completed | Match |
| `biller_refused` | SentToBiller → Failed | Match |
| `timeout` | SentToBiller → Unknown | Match |
| `hold_released` | Failed → Refunded | Match (detail in `sequence-refund.puml`) |

No `Unknown → Refunded` transition appears. `late_confirmation` / `late_refusal_or_not_found` belong to the refund diagram (§11).

**Fields, enums and tables referenced:**

| Element | Fields / values referenced | Class / ER status |
|---|---|---|
| `Payment` | `reference`, `idempotency_key`, `agent_id`, `service_id`, `bill_reference`, `amount`, `fee_amount`, `total_amount`, `state`, `biller_transaction_id`, `failure_reason` | Match `payments` |
| `IdempotencyRecord` | `idempotency_key`, `payment_id`, `response_snapshot` | Match `idempotency_records` |
| `PaymentStatusHistory` | `payment_id`, `from_state`, `to_state`, `event`, `created_at` | Match `payment_status_history` |
| `Commission` | `payment_id`, `agent_id`, `amount`, `rate` | Match `commissions` (UNIQUE `payment_id`) |
| `LedgerEntry` | `wallet_id`, `payment_id`, `entry_type` (HOLD, CHARGE, FEE_INCOME, COMMISSION), `bucket` (AVAILABLE, HELD), signed `amount` | Match `ledger_entries` |
| `FeeRule` / `LimitConfig` | `fee_type`, `fixed_amount`, `percentage`, `min_fee`, tier fields, `promo_start`, `promo_end`; `verification_level`, `daily_limit`, `min_payment`, `max_payment` | Match `fee_rules`, `limit_configs` |
| `Notification` | `channel` (SMS, PUSH), `template`, `status` (SENT / UNDELIVERED), `attempts` | Match `notifications` |
| `AuditLog` | `actor_id`, `action`, `entity_type`, `entity_id`, `reason`, `created_at` | Match `audit_logs` |
| `Wallet` | `user_id`, `currency`, derived `available_balance` / `held_balance` | Match `wallets` (no balance columns) |

**Methods referenced:**

| Element | Methods | Class status |
|---|---|---|
| `Payment` | `transition(event)` | Match |
| `BillerAdapter` | `inquire_bill(service_id, fields)`, `send_payment(payment)`, `handle_callback(payload)` | Match interface |
| `FraudChain` | `check(payment)` | Match |
| `FeeRule` (via `FeeService`) | `calculate(amount, on)` | Match |
| `Wallet` (via `WalletService`) | `hold`, `charge` | Match |

**Ledger writes:**

| Step | Entry type | Bucket effect | Wallet |
|---|---|---|---|
| Hold | `HOLD` | AVAILABLE -`total_amount`; HELD +`total_amount` | Customer |
| Completion | `CHARGE` | HELD -`amount` (bill amount) | Customer |
| Completion | `FEE_INCOME` | HELD -`fee_amount` (fee income) | Customer (satisfies `wallet_id` NOT NULL) |
| Completion | `COMMISSION` | AVAILABLE +`commission` (40% of fee) | Agent |

`CHARGE` + `FEE_INCOME` together consume the hold exactly once: `(-amount) + (-fee) = -total_amount`.

**Fixes applied during this review:**

1. `Payment` creation now sets `idempotency_key`, and the uniqueness note lists `payments.reference`, `payments.idempotency_key`, `idempotency_records.idempotency_key`, `idempotency_records.payment_id`.
2. The agent branch now persists a `Commission` row (`payment_id`, `agent_id`, `amount`, `rate = 0.40`) in addition to the `COMMISSION` ledger entry.
3. The fee is recorded as `FEE_INCOME` HELD -`fee_amount` on the customer wallet, so every ledger entry has a non-null `wallet_id` (no revenue-wallet table is required).
4. `AuditLog` records HOLD, CHARGE + FEE_INCOME, COMMISSION and the Completed transition (FR-25).
5. Every `transition()` appends a `payment_status_history` row; `failure_reason` is set on Rejected.
6. Single-payment `min_payment` / `max_payment` from `LimitConfig` is shown before the fraud chain (FR-18).
7. TopUpNet callbacks are shown entering through `BillerAdapter.handle_callback`; duplicate callbacks are ignored and logged.
8. `Biller.code` values (`ELECTROCO`, `AQUACO`, `TOPUPNET`, `NETCO`) are distinguished from display names.

**Remaining intentional notes:** the single-payment limit has no dedicated `FraudRule` class; it is a `PaymentService` check using `LimitConfig` (a `PaymentLimitRule` can be added in Phase 2 if the team prefers). `WalletService.credit_commission` is a service operation that writes a `COMMISSION` `LedgerEntry`; the `Wallet` domain class exposes `top_up` / `hold` / `release` / `charge`. Commission is a cross-wallet credit; the dictionary does not require double-entry ledger balancing.

## 11. Refund Failed Payment sequence verification

**Source:** `docs/design/sequence-refund.puml` (9 lifelines, a Dictionary §07 subset).

**Participant order:** `MobileApp` (2), `PaymentService` (4), `WalletService` (7), `Ledger` (8), `BillerAdapter` (9), `MockBiller` (10), `NotificationService` (11), `SmsProvider` (12), `AuditLog` (13). Relative order is preserved; omitted lifelines (`Customer`, `PaymentController`, `FeeService`, `FraudChain`) are not used by this flow.

**Transitions used (all match `state.puml`, Dictionary §06):**

| Event | Transition | Result |
|---|---|---|
| `request_sent` | FundsHeld → SentToBiller | Match |
| `biller_refused` | SentToBiller → Failed | Match |
| `timeout` | SentToBiller → Unknown | Match |
| `late_confirmation` | Unknown → Completed | Match |
| `late_refusal_or_not_found` | Unknown → Failed | Match |
| `hold_released` | Failed → Refunded | Match |

`Unknown` is never refunded directly; the release happens only after `Failed`.

**Fields, enums and tables referenced:** `Payment.failure_reason`, `PaymentStatusHistory`, `LedgerEntry` (`HOLD`, `HOLD_RELEASE`, buckets AVAILABLE / HELD), `Notification` (`SMS`, `PUSH`, `SENT`, `UNDELIVERED`, `attempts`), `AuditLog` (`actor_id` nullable for system events). All match the class diagram and ER.

**Methods referenced:** `BillerAdapter.send_payment(payment)` / `query_payment(reference)` (interface), `Wallet.release` (class), `Payment.transition(event)` (class). All match.

**Ledger / audit semantics:**

- `HOLD_RELEASE`: HELD -`total_amount`, AVAILABLE +`total_amount`, inserted in one transaction with a row-level wallet lock.
- Release is idempotent: HOLD must exist and HOLD_RELEASE must not exist; the `HOLD_NOT_FOUND` path does not mark the payment Refunded.
- `AuditLog.action = HOLD_RELEASE` (or `HOLD_RELEASE_FAILED`) with `actor_id = null` (system).

**Fixes applied during this review:**

1. Added the per-transition `payment_status_history` note (including `hold_released`).
2. Added a start-state note: the diagram replays from FundsHeld to derive `Failed` / `Unknown`; an already-Failed payment starts at the Failed branch.
3. Documented that release uniqueness is an application invariant because the ER has no ledger constraint (Phase 2 recommendation: partial unique index on `(payment_id, entry_type)` for `HOLD_RELEASE`).
4. Noted that no commission is created for a Failed/Rejected payment (US-17).

**Use-case boundary:** this sequence models the automatic `Failed → Refunded` hold release (FR-12 / FR-13), not the `RequestRefund` use case. `RequestRefund` and `ApproveRefund` cover refunds of completed payments (FR-27) and are intentionally not represented by this sequence.

## 12. Use Case diagram verification

**Source:** `docs/design/usecase.puml` (18 canonical use cases, 6 actors).

### 12.1 Actors

| Actor | Dictionary §01 role | Model mapping | Kind |
|---|---|---|---|
| `Customer` | Pays bills from own wallet | `User` role `CUSTOMER` | primary |
| `Agent` | Pays on behalf of a customer and earns commission | `User` role `AGENT` | primary |
| `Admin` | Manages billers, fees, limits and daily totals | `User` role `ADMIN` | primary |
| `Support` | Searches payments, blocks accounts, approves refunds | `User` role `SUPPORT` | primary |
| `Biller` | ElectroCo, AquaCo, TopUpNet; NetCo optional | External biller systems / `Biller`, `BillerService`, adapters | supporting / external |
| `SmsProvider` | SMS delivery | External SMS gateway / `NotificationService` | supporting / external |

The four human actors are roles of `User`, not separate persisted classes; the use-case diagram shows them as external user roles, matching Dictionary §01 and §11.

### 12.2 Canonical use case coverage (18/18)

| Use case | Primary actor(s) | Status |
|---|---|---|
| `RegisterCustomer` | Customer | Present / match |
| `UpgradeVerification` | Admin, Support | Present / match |
| `TopUpWallet` | Customer, Agent | Present / match |
| `ViewWallet` | Customer | Present / match |
| `ViewBillers` | Customer | Present / match |
| `InquireBill` | Customer, Agent | Present / match |
| `PayBill` | Customer | Present / match |
| `PayBillAsAgent` | Agent | Present / match |
| `CheckFraud` | Included by `PayBill` and `PayBillAsAgent` | Present / match |
| `RequestRefund` | Customer | Present / match |
| `ApproveRefund` | Support | Present / match |
| `ManageBillers` | Admin | Present / match |
| `EditFeesAndLimits` | Admin | Present / match |
| `SearchPayment` | Support | Present / match |
| `BlockAccount` | Support | Present / match |
| `UnblockAccount` | Support | Present / match |
| `ViewReconciliationReport` | Support, Admin | Present / match |
| `ViewDailyTotals` | Admin | Present / match |

### 12.3 Non-canonical use cases removed

| Removed use case | Reason | Represented instead by |
|---|---|---|
| `SendPaymentToBiller` | Internal step, not a Dictionary §02 use case | `PayBill` / `PayBillAsAgent` ↔ Biller association; `sequence-payment` send step |
| `RequeryUnknownPayment` | Internal retry / timeout rule | `sequence-payment` and `sequence-refund` requery paths |
| `ReceiveBillerCallback` | Internal integration step | `sequence-payment` `BillerAdapter.handle_callback` |
| `ReceiveSettlementFile` | Internal reconciliation input | `ViewReconciliationReport` ↔ Biller; `settlement_records` / reconciliation tables |
| `SendNotification` | Notification is a supporting-actor interaction, not a use case | `Notification` table; `SmsProvider` supporting association on `PayBill` / `PayBillAsAgent` (FR-22 / FR-23) |

### 12.4 Relationship verification

| Relationship | Type | Status |
|---|---|---|
| `PayBill` → `CheckFraud` | `<<include>>` | Match Dictionary §02 |
| `PayBillAsAgent` → `CheckFraud` | `<<include>>` | Match; explicit relationship replaces generalization |
| `InquireBill` ↔ Biller | association | Match |
| `PayBill` ↔ Biller | association | Match Dictionary §02 ("interacts with Biller") |
| `PayBillAsAgent` ↔ Biller | association | Match Dictionary §02 ("interacts with Biller") |
| `ViewReconciliationReport` ↔ Biller | association | Match settlement-file input (FR-26) |
| `PayBill` ↔ `SmsProvider` | association | Supporting actor for notifications (FR-22) |
| `PayBillAsAgent` ↔ `SmsProvider` | association | Supporting actor for notifications (FR-22 / FR-23) |
| `RequestRefund` | independent use case | Match; no `<<extend>>` from `PayBill` |
| `ApproveRefund` | Support use case | Match |
| `CheckFraud` | included use case | Match; not an actor |

### 12.5 Cross-diagram / FR mapping

| Use case(s) | Model elements | Sequence / FR |
|---|---|---|
| `RegisterCustomer`, `UpgradeVerification` | `User`, `VerificationLevel`, `AuditLog` | FR-1, FR-2 |
| `TopUpWallet`, `ViewWallet` | `Wallet`, `LedgerEntry`, `User` | FR-3–FR-5 |
| `ViewBillers`, `ManageBillers` | `Biller`, `BillerService`, `ServiceField` | FR-6, FR-7 |
| `InquireBill` | `BillerAdapter.inquire_bill`, `BillerService`, `ServiceField`, `FeeRule` / `LimitConfig` | FR-8, FR-16; inquiry step of `sequence-payment` |
| `PayBill`, `PayBillAsAgent` | `Payment`, `PaymentStatusHistory`, `IdempotencyRecord`, `Wallet` / `LedgerEntry`, `FeeRule` / `LimitConfig`, `FraudChain`, `Commission`, `Notification`, `AuditLog` | FR-9–FR-19, FR-22, FR-23, FR-25; `sequence-payment` |
| `CheckFraud` | `FraudChain`, `FraudRule` subclasses | FR-18, FR-19; `sequence-payment` |
| `RequestRefund`, `ApproveRefund` | `Payment` (`COMPLETED`), `AuditLog` | FR-27; not represented by `sequence-refund` |
| `SearchPayment` | `Payment`, `PaymentStatusHistory` | FR-20 |
| `BlockAccount`, `UnblockAccount` | `User.is_blocked` / `blocked_until`, `AuditLog` | FR-21 |
| `ViewReconciliationReport` | `SettlementRecord`, `ReconciliationReport`, `ReconciliationDifference`, `Biller` | FR-26 |
| `EditFeesAndLimits` | `FeeRule`, `LimitConfig` | FR-24 |
| `ViewDailyTotals` | `Payment`, `Commission`, `FeeRule` | FR-28 |

### 12.6 Use-case boundary notes

- `InquireBill` remains a separate canonical use case (FR-8); `sequence-payment` composes it as the first step of the pay flow. No `<<include>>` relationship is asserted in the use-case diagram.
- `RequestRefund` / `ApproveRefund` are independent of the automatic failed-payment release; `sequence-refund` covers the latter (FR-12 / FR-13), not FR-27.
- Notifications are supporting-actor interactions; `SendNotification` is not a use case.

### 12.7 Fixes applied

1. Removed five non-canonical internal use cases.
2. Replaced `PayBillAsAgent --|> PayBill` with explicit `<<include>> CheckFraud` and a Biller association.
3. Added Biller associations for `PayBill`, `PayBillAsAgent` and `ViewReconciliationReport`; added `SmsProvider` supporting associations.
4. Kept `RequestRefund` independent and added use-case boundary notes.
5. Added a diagram name for consistency with the other PlantUML sources.

## 13. Sign-off checklist

- [x] State names verified (8 payment states + all enums) across diagrams.
- [x] Every persisted class maps to a table and every table to a class (17/17).
- [x] Field names verified; logical→physical types documented.
- [x] Relationships and multiplicities verified, including dictionary `0..1` exceptions.
- [x] Held balance represented through `ledger_entries` (AVAILABLE/HELD buckets), not on `wallets`.
- [x] Pay Bill sequence uses all 13 Dictionary §07 lifelines in order.
- [x] Refund sequence uses a §07 subset and preserves relative order.
- [x] Both sequences use only Dictionary §06 transitions; no `Unknown → Refunded`.
- [x] Every field, enum value, table and ledger bucket used in either sequence exists in `class.puml` / `er.puml`.
- [x] Every ledger write names its wallet and satisfies `ledger_entries.wallet_id` NOT NULL.
- [x] Sequence ↔ model intentional mappings are documented (§8, §9).
- [x] All 18 Dictionary §02 use cases present with exact names; actor associations match.
- [x] All 6 Dictionary §01 actors mapped; human actors shown as `User` roles.
- [x] `PayBill` and `PayBillAsAgent` include `CheckFraud` and interact with Biller.
- [x] `RequestRefund` is independent; no `<<extend>>` from `PayBill`.
- [x] Non-canonical internal use cases removed; internal steps documented (§12).
- [x] Use-case ↔ class / ER / sequence / FR mapping documented (§12).
- [x] All six canonical PlantUML sources render without errors; the supplementary `domain-class.puml` also renders.
- [x] All remaining differences are intentional and listed in §8 and §12.

## 14. Reproduce

```
plantuml -DPLANTUML_LIMIT_SIZE=16384 -tpdf docs/design/*.puml
```

The wildcard includes the supplementary `domain-class.puml`; the canonical review set is `class.puml`, `er.puml`, `usecase.puml`, `state.puml`, `sequence-payment.puml` and `sequence-refund.puml`.


