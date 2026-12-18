---
id: command
aliases: []
tags: []
---
**Modules:** Identity (`src/identity/`), Wallet and Ledger (`src/wallet/`), Payment Processing (`src/payment/`)
**Owner:** Abdallah

## Problem

Identity, Wallet and Payment each need a small set of explicit operations: register or block an
account, top up or move wallet funds, and initiate, complete, fail, refund or report payments.
Those operations are invoked from HTTP routes, other module services, the TopUpNet callback and
the reconciliation worker. The caller should supply the request data and delegate the operation,
without reproducing validation, persistence, ledger, audit or state-transition logic.

The usual Command pattern would give each operation an object with an `execute()` method. Here
the system instead represents each operation as a module-level async function receiving the shared
`AsyncSession` and typed arguments. The implementation encapsulates operations as functions invoked
directly by the payment service. Requests are not represented as independent, first-class command
objects. Therefore, it represents a functional application of selected Command pattern principles
rather than a complete classical GoF implementation.

The difference from the classical pattern is concrete:

- **Classical Command:** a `Command` interface declaring `execute()` (sometimes `undo()`), one
  concrete command class per request carrying its parameters and a receiver reference, and an
  invoker that triggers the command without knowing its implementation. It makes commands
  first-class values that can be queued, logged, replayed, composed or undone.
- **PayLink implementation:** each route, callback or service imports a named function and calls
  it directly. The operation's parameters are function arguments or Pydantic request models, not
  command objects; the receiver is the domain model, repository, Wallet, Fees, Fraud or Audit
  service used inside the function. There is no `Command` base class, no `execute()` contract,
  no command invoker and no command history/undo.
- **Why it was done this way:** ADR-002 requires money-path work to run directly inside one
  database transaction. Ledger movement, fraud checks, fee calculation and audit logging cannot
  be queued or fired asynchronously; the caller and the operation must share one `AsyncSession`
  and commit or roll back together. The selected operations also do not need undo, replay or
  dynamic command history. Direct functions keep the transaction boundary explicit, make
  dependency injection and tests straightforward, and match the function-based style Identity
  already used. Events are reserved for post-commit side effects, not for executing commands.

## Code before

The command boundaries were refactored conceptually at design time, before the Wallet and
Payment implementations existed; there is no merged "code before" commit to quote.

The initial Wallet design considered a dedicated `WalletService` class and a `WalletResult`
return wrapper. In the recorded design decision the payment-facing primitives were changed to
return `LedgerEntry` (or `list[LedgerEntry]`), errors are raised as exceptions, and the operations
became module-level async functions matching Identity's service style. Payment's service layer
was then designed in the same function-oriented shape rather than as command classes. This was
a conceptual refactor before implementation, not a later refactor of working command objects.

## AI refactoring prompt and answer

The design prompt recorded in `docs/prompt-log.md` on 2026-12-15 for the wallet scaffold was:

> "Write the full plan for the wallet module." Follow-ups: "payment-facing primitives must return
> `LedgerEntry`, not `WalletResult`; use module-level functions with no dedicated `WalletService`
> class; `top_up_wallet` should return the same `LedgerEntry` as the service; ..."

The answer/decision was to use module-level async functions in `src/wallet/service.py`, export
the public operations from `src/wallet/__init__.py`, return ledger rows directly, and let the
route commit the top-up transaction. Payment followed the same approach for its service modules:
`inquire_bill`, `create_payment`, `apply_biller_result`, the refund operations and
`get_daily_totals` are imported functions called directly by routes, callbacks, reconciliation
and each other. The conceptual refactor was accepted before implementation; no explicit
`Command` class was removed by a later code change.

## Critique (what was wrong, unnecessary or risky)

- **What works well:** each use case has a named function, so the call site is readable and the
  transaction boundary is visible. Passing `db` explicitly lets the caller own a single
  transaction across Payment, Wallet, Fees, Fraud and Audit, as ADR-002 requires. Tests can
  call the operations with SQLite or test fakes and replace ports such as `BillerProvider`,
  `EventPublisher`, fee and fraud services.
- **Not a classical Command implementation:** there is no common `Command` interface, no
  polymorphic `execute()` dispatch, no invoker abstraction and no command history, undo, replay
  or queueing. A caller must import the concrete function; adding or changing an operation can
  change multiple imports and signatures. The pattern is therefore a convention rather than
  an enforced contract.
- **Transaction and side-effect responsibilities vary by operation:** Wallet primitives flush
  and leave the commit to the caller, while the wallet route commits; Identity's `register`,
  `unblock_user` and `verify_user` commit inside the service, while `block_user` only flushes
  and its route commits; Payment services commit internally before publishing events. This is
  workable because each caller is documented/tested, but inconsistent conventions make a new
  caller easy to get wrong.
- **Authorization is not uniform:** some operations take a token and decode the actor/role
  (`create_payment`, `apply_biller_result`, `request_refund`), while the payment-facing Wallet
  primitives accept `user_id` and trust the caller to have authorized it. Idempotency is also
  implemented specifically in payment initiation rather than by a general command dispatcher.
- **Coupling to receivers is explicit and direct:** Payment imports Wallet functions and Fees,
  Fraud and Identity services directly. That is intentional for the money path, but it means
  there is no command object boundary to swap the receiver or decorate an operation centrally.
  Changes to a function signature require updating all callers. The asynchronous events
  (`PaymentCompleted` and related events) are a separate Observer boundary and do not replace
  these direct command calls.

## Final code

Representative command-style functions and their direct invocation:

`src/wallet/service.py:123-143`:

```python
async def top_up(
    db: AsyncSession, user_id: UUID, amount: Money, *, description: str | None = None
) -> LedgerEntry:
    _require_positive(amount, "amount")
    wallet = await _wallet_by_user_id(db, user_id, lock=True)
    entry = LedgerEntry(
        wallet_id=wallet.id,
        entry_type=LedgerEntryType.TOPUP,
        bucket=LedgerBucket.AVAILABLE,
        amount=amount,
        description=description,
    )
    await _save_entries(db, [entry])
    await AuditLogService(db).record(
        action="TOPUP",
        entity_type="LedgerEntry",
        entity_id=entry.id,
        actor_id=user_id,
        reason=_audit_reason(description),
    )
    return entry
```

`src/wallet/routes.py:19-30`:

```python
@wallet_router.post("/topup", response_model=LedgerEntryResponse)
async def top_up_wallet(
    data: TopUpRequest,
    token: CurrentUser,
    db: SessionDB,
) -> LedgerEntryResponse:
    entry = await service_top_up_wallet(
        db, token, data.amount, description=data.description
    )
    await db.commit()
    return entry
```

`src/payment/routes.py:49-63`:

```python
@payment_router.post("/payments")
async def create_payment(
    data: PaymentCreateRequest,
    token: CurrentUser,
    db: SessionDB,
    biller_provider: BillerProviderDep,
    publisher: EventPublisherDep,
) -> PaymentResponse:
    return await initiation.create_payment(
        db,
        token,
        data,
        biller_provider=biller_provider,
        publisher=publisher,
    )
```

`src/payment/services/initiation.py:480-506`:

```python
async def create_payment(
    db: AsyncSession,
    token: str,
    data: PaymentCreateRequest,
    *,
    biller_provider: BillerAdapterProvider,
    publisher: EventPublisher,
    clock: Clock | None = None,
    fee_service: FeeService | None = None,
    fraud_chain: FraudChain | None = None,
    audit_log: AuditLogService | None = None,
    commission_service: CommissionService | None = None,
) -> PaymentResponse:
    return await _create(
        db,
        token,
        data,
        is_agent=False,
        biller_provider=biller_provider,
        publisher=publisher,
        clock=clock,
        fee_service=fee_service,
        fraud_chain=fraud_chain,
        audit_log=audit_log,
        commission_service=commission_service,
    )
```

`src/payment/services/initiation.py:464-477` shows the direct Wallet command call
used inside the payment operation:

```python
            await credit_commission(
                db, payment.agent_id, payment.id, commission.amount
            )
            await audit.record(
                action="COMMISSION",
                entity_type="Payment",
                entity_id=payment.id,
                actor_id=caller_id,
                reason="Agent commission earned",
            )
```

The complete set of payment operations follows the same shape:

```python
# src/payment/services/processing.py
async def apply_biller_result(
    db: AsyncSession,
    reference: str,
    result: BillerResult,
    *,
    publisher: EventPublisher,
    clock: Clock | None = None,
    fee_service: FeeService | None = None,
    audit_log: AuditLogService | None = None,
    commission_service: CommissionService | None = None,
) -> PaymentResponse: ...

# src/payment/services/refund.py
async def request_refund(
    db: AsyncSession, token: str, payment_id: UUID, data: RefundCreateRequest,
    *, audit_log: AuditLogService | None = None, clock: Clock | None = None,
) -> RefundRequestResponse: ...

async def approve_refund(
    db: AsyncSession, token: str, refund_id: UUID, data: RefundDecisionRequest,
    *, publisher: EventPublisher, clock: Clock | None = None,
    audit_log: AuditLogService | None = None,
) -> RefundRequestResponse: ...

# src/payment/services/reporting.py
async def get_daily_totals(
    db: AsyncSession, report_date: date,
    *, commission_service: CommissionService | None = None,
) -> DailyTotalsResponse: ...
```

### Where Command lives in the repository

| Folder | Role |
|---|---|
| `src/identity/routes.py`, `src/wallet/routes.py`, `src/payment/routes.py`, `src/biller_integration/routes.py` | Invokers that parse HTTP input and call a named operation directly |
| `src/identity/service.py` | Account command handlers (`register`, `login`, `block_user`, `unblock_user`, `verify_user`, query helpers) |
| `src/wallet/service.py` | Wallet and ledger command handlers (`top_up`, `hold`, `release`, `charge`, `credit_commission`, `credit_refund`) |
| `src/payment/services/initiation.py`, `processing.py`, `refund.py`, `reporting.py`, `fraud.py` | Payment use-case operations and public query functions |
| `src/payment/domain/`, `src/wallet/models.py`, `src/identity/models.py`, repositories | Domain models and receivers used by the functions |
| `src/shared/events.py`, `src/shared/broker/publisher.py` | Post-commit event boundary (Observer), not command invocation |
