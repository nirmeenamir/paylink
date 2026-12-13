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
| 2 | Fraud chain (daily limit, velocity, blocked account) | Habiba | TODO | TODO | TODO |
| 3 | TODO (Abdallah: idempotency or payment state machine) | Abdallah | TODO | TODO | TODO |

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

TODO (fill in after the Fraud work).

## 3. TODO
