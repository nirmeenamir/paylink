# Design patterns

Pattern notes for the design patterns used in PayLink (Habiba: Strategy and Chain of
Responsibility; Abdallah: State, Command and Singleton; Nirmeen: Observer).
Each note covers the problem, the code before, the AI refactoring prompt and answer, the
critique, and the final code.

## Pattern to folders

| Pattern | Where in the repository | Note |
|---|---|---|
| Strategy | `src/fees/domain/strategies.py`, `src/fees/domain/config.py` (`_strategy`), `src/fees/domain/fee_rule.py` | [strategy.md](strategy.md) |
| Chain of Responsibility | `src/fraud/domain/rule.py`, `src/fraud/domain/chain.py`, `src/fraud/domain/daily_limit.py`, `src/fraud/domain/velocity.py`, `src/fraud/domain/blocked_account.py`, `src/fraud/factory.py` | [chain-of-responsibility.md](chain-of-responsibility.md) |
| Observer | `src/shared/events.py`, `src/payment/events.py`, `src/notifications/service.py`, `src/shared/broker/publisher.py`, `src/workers/notifications.py` | [observer.md](observer.md) |
| State | `src/payment/domain/payment_state.py`, `src/payment/domain/payments.py`, `src/payment/domain/enums.py`, `src/payment/services/initiation.py`, `processing.py`, `refund.py` | [state.md](state.md) |
| Command | `src/identity/service.py`, `src/wallet/service.py`, `src/payment/services/initiation.py`, `processing.py`, `refund.py`, `reporting.py`, `fraud.py`, and the routes that invoke them (`src/identity/routes.py`, `src/wallet/routes.py`, `src/payment/routes.py`, `src/biller_integration/routes.py`) | [command.md](command.md) |
| Singleton | `src/core/database.py` (`engine`, `AsyncSessionLocal`, `get_session`), `src/core/config.py` (`get_database_settings`), `src/identity/dependency.py` (`SessionDB`) | [singleton.md](singleton.md) |
