# Module card: Fraud Checks (`src/fraud/`)

**Owner:** Habiba

| Field | Content |
|---|---|
| Stories covered | FR-18 (daily limit: a payment that would exceed the level's daily total is rejected with a clear reason), FR-19 (velocity: more than 5 payments in 60 seconds blocks the account for 10 minutes), FR-21 (a blocked account cannot pay) |
| Use cases | `CheckFraud` (included by `PayBill` / `PayBillAsAgent`: Payment calls `build_fraud_chain(db, clock).check(...)` in `src/payment/services/initiation.py`) |
| ADR followed | ADR-002 (direct call in the money path, inside one transaction), ADR-003 (Fraud owns no tables: limits through `FeeService`, payment history through Payment's public `total_paid_on` / `count_since`, blocked status through Identity's `is_blocked` / `block_user`) |
| Public interface | `src/fraud/__init__.py` exports `FraudChain`, `FraudRequest`, `FraudResult`, `FraudCode`, `FraudRule`, `DailyLimitRule`, `VelocityRule`, `BlockedAccountRule`, the ports `AccountDirectory`, `PaymentHistory`, `LimitsProvider`, and `build_fraud_chain(db, clock)`. `FraudChain.check(request)` runs the rules in order (daily limit → velocity → blocked account) and stops at the first failure. Adapters: `IdentityAccountDirectory` (`src/fraud/adapters/identity.py`), `SqlPaymentHistory` (`src/fraud/adapters/payment.py`). Rejection codes: `DAILY_LIMIT_EXCEEDED`, `VELOCITY_EXCEEDED`, `ACCOUNT_BLOCKED` |
| Events in / out | None. Fraud publishes and consumes no events |
| Tests | `tests/unit/fraud/` — 52 tests in 9 files (the three rules, the chain, `FraudResult`, exports, wiring with real SQLite, `IdentityAccountDirectory`, NFR-7 configurability). Each rule and the chain also have in-memory fakes in `tests/fakes/fraud_ports.py`. Coverage of `src/fraud/domain` 100% except the `Protocol` bodies in `ports.py` and one branch in `rule.py` |
| Patterns | Chain of Responsibility (`FraudRule` links via `set_next`; `FraudChain` runs the first link) — see `docs/patterns/chain-of-responsibility.md` |
| Known limitations | Payment calls `build_fraud_chain` in `src/payment/services/initiation.py`. The single-payment min/max check (FR-18) belongs to Payment per `sequence-payment.puml`, not to the chain; it is implemented in `create_payment`/`create_agent_payment`. `FraudChain` mutates the links of the rule instances it receives, so the same rule objects cannot be shared between two chains. `FraudResult.code` is a plain `str` (the `FraudCode` enum is not enforced by the type). `VelocityRule.evaluate` writes the temporary block through Identity inside the check |
