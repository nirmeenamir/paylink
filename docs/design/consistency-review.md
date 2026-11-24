# PayLink — Class Diagram ↔ ER Diagram Consistency Review

**Phase 1 · Design**  
**Sources:** `docs/design/class.puml`, `docs/design/er.puml`, `PayLink_Team_Naming_Dictionary_FINAL.md` (§03–§06, §10).

## 1. Purpose and method

This review checks that the logical domain model (class diagram) and the physical data model (ER diagram) describe the same system. The two diagrams were compared name-by-name and field-by-field. Four dimensions were verified, plus the held-balance rule:

1. State / enum names
2. Classes ↔ tables
3. Fields
4. Relationships / multiplicities
5. Held balance represented through ledger entries

Both diagrams were rendered from their PlantUML sources to confirm they are valid.

## 2. Result summary

| Check | Result |
|---|---|
| Persisted classes vs tables | 17 ↔ 17 (1:1) |
| Enum / state names | Match |
| Field names | Match (types are logical → physical) |
| Relationships / multiplicities | Match, including dictionary `0..1` exceptions |
| Held balance via ledger entries | Correct (no balance columns on wallet) |
| **Verdict** | **PASS** — only intentional mappings remain (see §8) |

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

## 9. Sign-off checklist

- [x] State names verified (8 payment states + all enums) across diagrams.
- [x] Every persisted class maps to a table and every table to a class (17/17).
- [x] Field names verified; logical→physical types documented.
- [x] Relationships and multiplicities verified, including dictionary `0..1` exceptions.
- [x] Held balance represented through `ledger_entries` (AVAILABLE/HELD buckets), not on `wallets`.
- [x] Both PlantUML sources render without errors.
- [x] All remaining differences are intentional and listed in §8.

## 10. Reproduce

```
plantuml docs/design/class.puml docs/design/er.puml
```
