# Design patterns

Pattern notes for the patterns owned by Habiba (Fees and Commissions, Fraud Checks).
Each note covers the problem, the code before, the AI refactoring prompt and answer, the
critique, and the final code.

## Pattern to folders

| Pattern | Where in the repository | Note |
|---|---|---|
| Strategy | `src/fees/domain/strategies.py`, `src/fees/domain/config.py` (`_strategy`), `src/fees/domain/fee_rule.py` | [strategy.md](strategy.md) |
| Chain of Responsibility | `src/fraud/domain/rule.py`, `src/fraud/domain/chain.py`, `src/fraud/domain/daily_limit.py`, `src/fraud/domain/velocity.py`, `src/fraud/domain/blocked_account.py`, `src/fraud/factory.py` | [chain-of-responsibility.md](chain-of-responsibility.md) |
| Observer | `src/shared/events.py`, `src/payment/events.py`, `src/notifications/service.py`, `src/shared/broker/publisher.py`, `src/workers/notifications.py` | [observer.md](observer.md) |
