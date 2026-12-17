# Pattern: Strategy — fee calculation

**Module:** Fees and Commissions (`src/fees/`)
**Owner:** Habiba

## Problem

PayLink charges one service fee per payment, in three different shapes fixed by the brief (§2.6):

- electricity and water: a fixed 2.50 EGP;
- mobile top-up: 1.5 % of the amount, with a minimum of 1 EGP;
- internet: 2 EGP up to 200 EGP, and 4 EGP above it.

Each biller service stores its shape in `fee_rules` (`fee_type` = fixed / percentage / tiered).
An admin can change the shape and its numbers without redeploying (FR-24), and can put the rule
on a promotion (the fee becomes the configured promotion fee, 0 by default). Payment needs one
call (`FeeService.calculate_fee` / `quote`) that returns the right fee whichever shape is stored,
and adding a new shape must not change the caller.

## Code before

First version (`36c79f6`, `src/fees/domain/strategies.py`): every concrete strategy repeated
the amount check and its own parameter checks. `commission.py` repeated the fee and rate
checks as well.

```python
class FeeStrategy(ABC):
    """Calculates the service fee PayLink charges for one payment amount."""

    @abstractmethod
    def calculate(self, amount: Money) -> Money: ...


class FixedFeeStrategy(FeeStrategy):
    """Same fee for every amount (electricity and water: 2.50 EGP)."""

    def __init__(self, fee: Money) -> None:
        if fee < 0:
            raise ValueError("fee must not be negative")
        self.fee = fee

    def calculate(self, amount: Money) -> Money:
        if amount <= 0:
            raise ValueError("amount must be positive")
        return self.fee


class PercentageFeeStrategy(FeeStrategy):
    """A percentage of the amount with a minimum (mobile top-up: 1.5%, min 1 EGP)."""

    def __init__(self, rate: Decimal, min_fee: Money) -> None:
        if rate < 0 or rate > 1:
            raise ValueError("rate must be between 0 and 1")
        if min_fee < 0:
            raise ValueError("min_fee must not be negative")
        self.rate = rate
        self.min_fee = min_fee

    def calculate(self, amount: Money) -> Money:
        if amount <= 0:
            raise ValueError("amount must be positive")
        fee = amount * self.rate
        return fee if fee >= self.min_fee else self.min_fee


class TieredFeeStrategy(FeeStrategy):
    """Low fee up to a threshold (included), high fee above it (internet: 2 / 4 EGP)."""

    def __init__(self, threshold: Money, low_fee: Money, high_fee: Money) -> None:
        if low_fee < 0 or high_fee < 0:
            raise ValueError("fees must not be negative")
        if high_fee < low_fee:
            raise ValueError("high_fee must not be below low_fee")
        self.threshold = threshold
        self.low_fee = low_fee
        self.high_fee = high_fee

    def calculate(self, amount: Money) -> Money:
        if amount <= 0:
            raise ValueError("amount must be positive")
        return self.low_fee if amount <= self.threshold else self.high_fee
```

## AI refactoring prompt and answer

No prompt is recorded in `docs/prompt-log.md` for the fee strategies or for the refactor
commit `f27745e` (the 2026-12-13 entries in the log cover the test setup, the CI coverage
question and the fraud tests only). The commit `f27745e` also names no AI tool. What is
recorded is the change itself: `FeeStrategy.calculate` now checks the amount once and calls
the abstract `_fee_for`, the parameter checks moved to `src/fees/domain/validation.py`
(`require_non_negative`, `require_rate`), and `calculate_commission` uses the same helpers.

## Critique (what was wrong, unnecessary or risky)

- **Repeated guard (wrong):** `if amount <= 0` was copy-pasted in all three `calculate`
  methods, so a new strategy could easily forget it. Moving it to the base class fixes that.
- **Still bypassable (risky):** the base guard only runs for subclasses that implement
  `_fee_for`. A subclass that overrides `calculate` skips the check: a subclass of
  `FixedFeeStrategy` returning `Money("0.00")` accepts `amount = -1.00`. Python has no
  `final`; the template-method contract has to be enforced by review or a test on subclasses.
- **Missing validation (gap):** `TieredFeeStrategy` validates both fees but not `threshold`.
  `TieredFeeStrategy(Money("-5.00"), Money("2.00"), Money("4.00"))` is accepted and charges the
  high fee for a 1.00 bill. A `require_non_negative(threshold, "threshold")` is missing.
- **Inconsistent check in promotion (risky):** `FeeRule.calculate` returns `promotion_fee`
  before calling `strategy.calculate`, so during an active promotion `amount = 0` returns
  0.00 while off-promotion it raises `ValueError("amount must be positive")`.
- **Fine as is:** `max(amount * self.rate, self.min_fee)` replaced the `if` in
  `PercentageFeeStrategy`; same result, one line.

## Final code

`src/fees/domain/strategies.py`:

```python
class FeeStrategy(ABC):
    """Calculates the service fee PayLink charges for one payment amount.

    ``calculate`` checks the amount once; subclasses only implement ``_fee_for``.
    """

    def calculate(self, amount: Money) -> Money:
        if amount <= 0:
            raise ValueError("amount must be positive")
        return self._fee_for(amount)

    @abstractmethod
    def _fee_for(self, amount: Money) -> Money: ...


class FixedFeeStrategy(FeeStrategy):
    """Same fee for every amount (electricity and water: 2.50 EGP)."""

    def __init__(self, fee: Money) -> None:
        require_non_negative(fee, "fee")
        self.fee = fee

    def _fee_for(self, amount: Money) -> Money:
        return self.fee


class PercentageFeeStrategy(FeeStrategy):
    """A percentage of the amount with a minimum (mobile top-up: 1.5%, min 1 EGP)."""

    def __init__(self, rate: Decimal, min_fee: Money) -> None:
        require_rate(rate)
        require_non_negative(min_fee, "min_fee")
        self.rate = rate
        self.min_fee = min_fee

    def _fee_for(self, amount: Money) -> Money:
        return max(amount * self.rate, self.min_fee)


class TieredFeeStrategy(FeeStrategy):
    """Low fee up to a threshold (included), high fee above it (internet: 2 / 4 EGP)."""

    def __init__(self, threshold: Money, low_fee: Money, high_fee: Money) -> None:
        require_non_negative(low_fee, "low_fee")
        require_non_negative(high_fee, "high_fee")
        if high_fee < low_fee:
            raise ValueError("high_fee must not be below low_fee")
        self.threshold = threshold
        self.low_fee = low_fee
        self.high_fee = high_fee

    def _fee_for(self, amount: Money) -> Money:
        return self.low_fee if amount <= self.threshold else self.high_fee
```

`src/fees/domain/validation.py`:

```python
def require_non_negative(value: Money, name: str) -> None:
    if value < 0:
        raise ValueError(f"{name} must not be negative")


def require_rate(rate: Decimal, name: str = "rate") -> None:
    if rate < 0 or rate > 1:
        raise ValueError(f"{name} must be between 0 and 1")
```

The shape is chosen from the stored rule in `FeeRuleConfig._strategy`
(`src/fees/domain/config.py`); an admin change is read on the next call:

```python
    def _strategy(self) -> FeeStrategy:
        if self.fee_type == "fixed":
            if self.fixed_amount is None:
                raise ValueError("a fixed fee needs fixed_amount")
            return FixedFeeStrategy(self.fixed_amount)
        if self.fee_type == "percentage":
            if self.percentage is None or self.min_fee is None:
                raise ValueError("a percentage fee needs percentage and min_fee")
            return PercentageFeeStrategy(self.percentage / 100, self.min_fee)
        if self.fee_type == "tiered":
            if (
                self.tier_threshold is None
                or self.tier_low_fee is None
                or self.tier_high_fee is None
            ):
                raise ValueError(
                    "a tiered fee needs tier_threshold, tier_low_fee and tier_high_fee"
                )
            return TieredFeeStrategy(self.tier_threshold, self.tier_low_fee, self.tier_high_fee)
        raise ValueError(f"unknown fee type: {self.fee_type}")
```
