# Pattern: Chain of Responsibility — fraud checks

**Module:** Fraud Checks (`src/fraud/`)
**Owner:** Habiba

## Problem

Before a payment is sent to the biller, PayLink runs three independent checks and rejects
the payment at the first one that fails, with a machine-readable code and a clear reason:

1. **Daily limit** (FR-18): today's paid total plus this payment must stay within the
   verification level's daily limit (5,000 EGP basic, 30,000 EGP verified).
2. **Velocity** (FR-19): more than 5 payments in 60 seconds blocks the account for 10 minutes.
3. **Blocked account** (FR-21): a blocked account cannot pay.

Payment should call one entry point with the payment and get one `FraudResult`; adding or
changing a rule must not change the caller. Fraud owns no tables (ADR-003) and the money
path calls it directly inside one transaction (ADR-002).

## Code before

First version (`1904907`, `src/fraud/domain/chain.py`): the links were built with a manual
loop, and every rule returned a bare string code.

```python
class FraudChain:
    def __init__(self, rules: Sequence[FraudRule]) -> None:
        self._first: FraudRule | None = None
        previous: FraudRule | None = None
        for rule in rules:
            if previous is None:
                self._first = rule
            else:
                previous.set_next(rule)
            previous = rule

    async def check(self, request: FraudRequest) -> FraudResult:
        if self._first is None:
            return FraudResult.ok()
        return await self._first.handle(request)
```

```python
# in DailyLimitRule.evaluate (1904907)
return FraudResult.rejected(
    "DAILY_LIMIT_EXCEEDED",
    f"Daily limit of {limit} EGP would be exceeded",
)
```

## AI refactoring prompt and answer

The only prompt recorded in `docs/prompt-log.md` for this module is the red step
(2026-12-13, habiba, "Fraud tests", Claude Sonnet 5.5):

> "Write the failing tests (red step) for the fraud chain: daily limit, velocity and blocked
> account, using FakeClock (prompt translated from Arabic)."

Answer: 31 tests and fakes in `tests/unit/fraud/` and `tests/fakes/fraud_ports.py`, which
failed before the code existed. The recorded verdict was "Fixed": `ruff check` failed with
I001 (import order) in 5 test files because the modules did not exist yet when ruff sorted
the imports; it was fixed separately in `7750b8d` so the TDD commits stay clean.

No prompt is recorded for the refactor commit `0230480` itself, and the commit names no AI
tool. The refactor moved rejection strings into `FraudCode(StrEnum)` and replaced the link
loop with `itertools.pairwise`.

## Critique (what was wrong, unnecessary or risky)

- **Magic strings (wrong):** the three rules returned untyped strings; a typo would go
  unnoticed and Payment would see an unknown code. `FraudCode` fixes the source of the codes,
  but `FraudResult.code` is still typed `str | None`, so `FraudResult.rejected("ANYTHING", "x")`
  is still accepted. A `FraudCode | None` field would type it end to end.
- **Mutable links (risky):** `FraudChain.__init__` links the rules by calling
  `rule.set_next(...)` on the passed instances. Reusing the same rule objects in a second
  chain overwrites their links (checked: after building `[r2, r3]`, `r2._next` is `r3` even
  inside the first chain). Rules should be cloned or the chain should keep a list instead
  of mutating shared objects.
- **Recursion (minor):** `handle` calls `await self._next.handle(request)` recursively; fine
  for three rules, a growing chain would hit the recursion limit. A loop over the rules
  would be simpler.
- **Write inside a check (risky):** `VelocityRule.evaluate` calls
  `accounts.block_temporarily(...)` while checking. The check is not read-only: Identity
  writes `is_blocked` / `blocked_until` and a `USER_BLOCKED` audit row with `actor_id = None`
  even before Payment decides what to do with the result.
- **`pairwise` (fine):** the refactored link loop is correct; an empty chain returns
  `FraudResult.ok()`.

## Final code

`src/fraud/domain/rule.py`:

```python
class FraudRule(ABC):
    """One check. If it passes, it hands the payment to the next rule."""

    def __init__(self) -> None:
        self._next: FraudRule | None = None

    def set_next(self, rule: FraudRule) -> FraudRule:
        self._next = rule
        return rule

    async def handle(self, request: FraudRequest) -> FraudResult:
        result = await self.evaluate(request)
        if not result.passed or self._next is None:
            return result
        return await self._next.handle(request)

    @abstractmethod
    async def evaluate(self, request: FraudRequest) -> FraudResult: ...
```

`src/fraud/domain/chain.py`:

```python
class FraudChain:
    def __init__(self, rules: Sequence[FraudRule]) -> None:
        for current, following in pairwise(rules):
            current.set_next(following)
        self._first = rules[0] if rules else None

    async def check(self, request: FraudRequest) -> FraudResult:
        if self._first is None:
            return FraudResult.ok()
        return await self._first.handle(request)
```

`src/fraud/domain/codes.py`:

```python
class FraudCode(StrEnum):
    DAILY_LIMIT_EXCEEDED = "DAILY_LIMIT_EXCEEDED"
    VELOCITY_EXCEEDED = "VELOCITY_EXCEEDED"
    ACCOUNT_BLOCKED = "ACCOUNT_BLOCKED"
```

The three concrete rules extend `FraudRule` and implement `evaluate`:
`src/fraud/domain/daily_limit.py` (`DailyLimitRule`), `src/fraud/domain/velocity.py`
(`VelocityRule`), `src/fraud/domain/blocked_account.py` (`BlockedAccountRule`). They are
wired in `src/fraud/factory.py` in this order:

```python
def build_fraud_chain(db: AsyncSession, clock: Clock | None = None) -> FraudChain:
    """The daily-limit, velocity and blocked-account rules, in that order."""
    clock = clock or SystemClock()
    settings = get_business_config().fraud
    history = SqlPaymentHistory(db)
    accounts = IdentityAccountDirectory(db, clock)
    limits = build_fee_service(db)
    return FraudChain(
        [
            DailyLimitRule(history=history, limits=limits, clock=clock),
            VelocityRule(
                history=history,
                accounts=accounts,
                clock=clock,
                max_payments=settings.velocity_max_payments,
                window_seconds=settings.velocity_window_seconds,
                block_minutes=settings.velocity_block_minutes,
            ),
            BlockedAccountRule(accounts=accounts, clock=clock),
        ]
    )
```
