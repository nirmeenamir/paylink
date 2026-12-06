"""Test-only stub for ``WalletService``.

The real wallet service does not exist yet. This stub records every call and
returns a configurable outcome, so ``PaymentService`` tests and the hard-case
tests can be written before the wallet module lands. Replace it with the real
module contract once that is defined.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from src.shared.money import Money


@dataclass(frozen=True, slots=True)
class WalletResult:
    ok: bool = True
    reason: str | None = None
    entry_ids: tuple[UUID, ...] = ()


@dataclass(frozen=True, slots=True)
class WalletCall:
    operation: str
    wallet_id: UUID | None = None
    agent_id: UUID | None = None
    total: Money | None = None
    amount: Money | None = None
    fee_amount: Money | None = None
    payment: Any = None
    commission: Any = None


class StubWalletService:
    def __init__(
        self,
        *,
        top_up_result: WalletResult | None = None,
        hold_result: WalletResult | None = None,
        charge_result: WalletResult | None = None,
        release_result: WalletResult | None = None,
        commission_result: WalletResult | None = None,
    ) -> None:
        self.top_up_result = top_up_result or WalletResult()
        self.hold_result = hold_result or WalletResult()
        self.charge_result = charge_result or WalletResult()
        self.release_result = release_result or WalletResult()
        self.commission_result = commission_result or WalletResult()

        self.calls: list[WalletCall] = []
        self.top_ups: list[WalletCall] = []
        self.holds: list[WalletCall] = []
        self.charges: list[WalletCall] = []
        self.releases: list[WalletCall] = []
        self.commissions: list[WalletCall] = []

    async def top_up(self, wallet_id: UUID, amount: Money) -> WalletResult:
        call = WalletCall("top_up", wallet_id=wallet_id, amount=amount)
        self._record(call, self.top_ups)
        return self.top_up_result

    async def hold(self, total: Money, payment: Any) -> WalletResult:
        call = WalletCall("hold", total=total, payment=payment)
        self._record(call, self.holds)
        return self.hold_result

    async def charge(
        self,
        total: Money,
        amount: Money,
        fee_amount: Money,
        payment: Any,
    ) -> WalletResult:
        call = WalletCall(
            "charge",
            total=total,
            amount=amount,
            fee_amount=fee_amount,
            payment=payment,
        )
        self._record(call, self.charges)
        return self.charge_result

    async def release(self, total: Money, payment: Any) -> WalletResult:
        call = WalletCall("release", total=total, payment=payment)
        self._record(call, self.releases)
        return self.release_result

    async def credit_commission(self, agent_id: UUID, commission: Any) -> WalletResult:
        call = WalletCall(
            "credit_commission",
            agent_id=agent_id,
            commission=commission,
        )
        self._record(call, self.commissions)
        return self.commission_result

    def _record(self, call: WalletCall, bucket: list[WalletCall]) -> None:
        self.calls.append(call)
        bucket.append(call)
