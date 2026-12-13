# TDD evidence

Brief section 4 (Phase 2, item 2): for at least 3 features the commit history must show
**red** (failing test first), **green** (minimal code), **refactor** (cleanup).

Rules for the team:
- Three separate commits per feature, in this order, with the prefixes `test(red):`, `feat(green):`, `refactor:`.
- The red commit must fail in CI/locally. Paste the failing output summary below.
- Fill in the real commit hashes after pushing (`git log --oneline`).

| # | Feature | Owner | Red commit | Green commit | Refactor commit | Failing output (red) |
|---|---------|-------|------------|--------------|-----------------|----------------------|
| 1 | Fee strategies (fixed, percentage, tiered, promotion) | Habiba | TODO | TODO | TODO | TODO |
| 2 | Fraud chain (daily limit, velocity, blocked account) | Habiba | TODO | TODO | TODO | TODO |
| 3 | TODO (Abdallah: idempotency or payment state machine) | Abdallah | TODO | TODO | TODO | TODO |

## Notes per feature

### 1. Fee strategies
- Requirement: FR-16, FR-24; brief section 2.6.
- Tests: `tests/unit/fees/`
- Code: `src/fees/domain/`

### 2. Fraud chain
- Requirement: FR-18, FR-19, FR-21; brief section 2.6.
- Tests: `tests/unit/fraud/`
- Code: `src/fraud/domain/`

### 3. TODO
