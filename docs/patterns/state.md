---
id: state
aliases: []
tags: []
---
**Module:** Payment Processing (`src/payment/`)
**Owner:** Abdallah

## Problem

FR-11 requires every payment to be in exactly one of the eight states defined in
`docs/design/class.puml` and `docs/design/state.puml`, with exactly the allowed transitions and
clear rejection of invalid ones. The same rules are reached from payment initiation, biller
responses, callbacks, reconciliation and failed-payment release. Putting `if payment.state == ...`
checks in each service would duplicate the transition rules and make invalid transitions easy to
miss. The payment entity therefore delegates each event to a state object that knows only the
transitions allowed from that state.

The implementation is an explicit State pattern: `PaymentState` is the abstract interface,
the eight concrete classes represent `INITIATED`, `FUNDS_HELD`, `SENT_TO_BILLER`, `COMPLETED`,
`FAILED`, `UNKNOWN`, `REJECTED` and `REFUNDED`, and `Payment.transition(event)` is the context
entry point that chooses the current state object and applies its event method.

## Code before

The state hierarchy was refactored conceptually before implementation, not refactored from an
earlier executable implementation. `docs/design/state.puml` and the `PaymentState` section of
`docs/design/class.puml` fixed the eight states, nine transitions and nine event methods during
design. The first payment-domain skeleton (`d189746`) created the state method names and the
first domain green step (`a8dc647`) filled them in. No earlier merged `Payment` implementation
using a different transition mechanism exists to quote; the conceptual change was from putting
transition logic in services to delegating it to explicit state classes.

The relevant design rule is that final states (`COMPLETED`, `REJECTED`, `REFUNDED`) reject every
event, `UNKNOWN` has no direct transition to `REFUNDED`, and a failed payment releases its hold
before becoming `REFUNDED`.

## AI refactoring prompt and answer

The state implementation prompt was:

> "Implement the payment state as described in the class.puml, it follows the state pattern strictly"

The answer produced `PaymentState` and the eight concrete state classes in
`src/payment/domain/payment_state.py`, with `Payment` in `src/payment/domain/payments.py`
mapping its persisted `PaymentStatus` to the matching state class and delegating `transition`
to that object. Invalid events are rejected by the base class `_reject` method. The design
prompt and accepted result are recorded in `docs/prompt-log.md` on 2026-12-17; the state classes
were moved into `payment_state.py` during that implementation phase. As with Command, this was
a conceptual refactor before implementation rather than a refactor of existing code.

## Critique (what was wrong, unnecessary or risky)

- **Strict delegation is implemented:** there is one concrete class per state, each declares
  its `status` and only overrides the events allowed from that state. The base class rejects
  every other event with `ValueError`, and `Payment.transition` validates the event name and
  changes the persisted state to the returned state's status. The final states have no outgoing
  transitions, and `UnknownState` only handles late confirmation/refusal.
- **Duplicated status mapping (maintenance risk):** `_STATE_CLASSES` in `payments.py` maps each
  `PaymentStatus` to its state class, while each state class already declares the same status.
  Adding or renaming a state requires updating both places; the current tests cover all eight
  classes, but the duplication is easy to get out of sync.
- **A stale unused method remains:** `Payment.reconcile_outcome()` still raises
  `NotImplementedError`, although late confirmation/refusal and reconciliation now go through
  `apply_biller_result` and `release_failed_payment`. Keeping a dead stub beside the working
  state machine is misleading.
- **The state object does not provide locking:** callers must load the payment with
  `SELECT ... FOR UPDATE` before transitioning. `apply_biller_result` and refund operations do
  this, but the state class itself only computes a transition. Persistence of history, wallet
  side effects, audit entries and event publication remain service responsibilities, which is
  good separation but means a service can forget to record history or audit around a valid
  transition.
- **Refund semantics can surprise readers:** approval of a refund for a `COMPLETED` payment
  leaves the payment in `COMPLETED` and does not use `RefundedState`; `RefundedState` is reached
  from `FailedState.on_hold_released()`. This matches the recorded refund interpretation and
  the state diagram's failed-payment flow, but the naming is easy to misread.
- **`initiate()` is not a state event:** `Payment.initiate()` only checks that the current
  status is `INITIATED` and returns the payment; it does not create a transition. That is fine
  for the initial persisted row, but differs from the other convenience methods.

## Final code

`src/payment/domain/payment_state.py`:

```python
from __future__ import annotations

from abc import ABC
from typing import TYPE_CHECKING

from .enums import PaymentStatus

if TYPE_CHECKING:
    from .payments import Payment


class PaymentState(ABC):  # noqa: B024
    status: PaymentStatus

    def __init__(self, payment: Payment) -> None:
        self._payment = payment

    def _reject(self, event: str) -> PaymentState:
        raise ValueError(
            f"event {event!r} is not allowed from {type(self).__name__}"
        )

    def on_fraud_passed(self) -> PaymentState:
        return self._reject("on_fraud_passed")

    def on_fraud_failed(self) -> PaymentState:
        return self._reject("on_fraud_failed")

    def on_request_sent(self) -> PaymentState:
        return self._reject("on_request_sent")

    def on_biller_confirmed(self) -> PaymentState:
        return self._reject("on_biller_confirmed")

    def on_biller_refused(self) -> PaymentState:
        return self._reject("on_biller_refused")

    def on_timeout(self) -> PaymentState:
        return self._reject("on_timeout")

    def on_late_confirmation(self) -> PaymentState:
        return self._reject("on_late_confirmation")

    def on_late_refusal(self) -> PaymentState:
        return self._reject("on_late_refusal")

    def on_hold_released(self) -> PaymentState:
        return self._reject("on_hold_released")


class InitiatedState(PaymentState):
    status = PaymentStatus.INITIATED

    def on_fraud_passed(self) -> PaymentState:
        return FundsHeldState(self._payment)

    def on_fraud_failed(self) -> PaymentState:
        return RejectedState(self._payment)


class FundsHeldState(PaymentState):
    status = PaymentStatus.FUNDS_HELD

    def on_request_sent(self) -> PaymentState:
        return SentToBillerState(self._payment)


class SentToBillerState(PaymentState):
    status = PaymentStatus.SENT_TO_BILLER

    def on_biller_confirmed(self) -> PaymentState:
        return CompletedState(self._payment)

    def on_biller_refused(self) -> PaymentState:
        return FailedState(self._payment)

    def on_timeout(self) -> PaymentState:
        return UnknownState(self._payment)


class CompletedState(PaymentState):
    status = PaymentStatus.COMPLETED


class FailedState(PaymentState):
    status = PaymentStatus.FAILED

    def on_hold_released(self) -> PaymentState:
        return RefundedState(self._payment)


class UnknownState(PaymentState):
    status = PaymentStatus.UNKNOWN

    def on_late_confirmation(self) -> PaymentState:
        return CompletedState(self._payment)

    def on_late_refusal(self) -> PaymentState:
        return FailedState(self._payment)


class RejectedState(PaymentState):
    status = PaymentStatus.REJECTED


class RefundedState(PaymentState):
    status = PaymentStatus.REFUNDED


__all__ = [
    "CompletedState",
    "FailedState",
    "FundsHeldState",
    "InitiatedState",
    "PaymentState",
    "RefundedState",
    "RejectedState",
    "SentToBillerState",
    "UnknownState",
]
```

`src/payment/domain/payments.py` — context mapping and delegation:

```python
_STATE_CLASSES: dict[PaymentStatus, type[PaymentState]] = {
    PaymentStatus.INITIATED: InitiatedState,
    PaymentStatus.FUNDS_HELD: FundsHeldState,
    PaymentStatus.SENT_TO_BILLER: SentToBillerState,
    PaymentStatus.COMPLETED: CompletedState,
    PaymentStatus.FAILED: FailedState,
    PaymentStatus.UNKNOWN: UnknownState,
    PaymentStatus.REJECTED: RejectedState,
    PaymentStatus.REFUNDED: RefundedState,
}
```

```python
    def transition(self, event: str) -> None:
        current_state = _STATE_CLASSES[self.state](self)
        handler = getattr(current_state, event, None)
        if not event.startswith("on_") or not callable(handler):
            raise ValueError(f"unknown payment event: {event!r}")
        next_state = handler()
        self.state = next_state.status
```

`src/payment/domain/enums.py` defines the persisted states:

```python
class PaymentStatus(StrEnum):
    INITIATED = "INITIATED"
    FUNDS_HELD = "FUNDS_HELD"
    SENT_TO_BILLER = "SENT_TO_BILLER"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"
    REJECTED = "REJECTED"
    REFUNDED = "REFUNDED"
```

### Where State lives in the repository

| Folder | Role |
|---|---|
| `src/payment/domain/payment_state.py` | State interface and the eight concrete state classes |
| `src/payment/domain/payments.py` | Context (`Payment`) delegates `transition(event)` to the current state |
| `src/payment/domain/enums.py` | Persisted `PaymentStatus` values |
| `src/payment/services/initiation.py`, `processing.py`, `refund.py` | Lock/load payments, invoke transitions, save status history, move money and record audit entries |
| `src/payment/domain/history.py` | `PaymentStatusHistory` record of transitions |
