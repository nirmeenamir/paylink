# ADR-003: Data ownership
 
**Status:** Accepted  
**Date:** 2026-12-06 (amended 2026-12-11)
 
## Context
 
The system uses one PostgreSQL database with 17 tables (18 with `refund_requests`, 19 if an outbox table is added). Several modules need data owned by others: Payment needs the biller service and the fee, Reconciliation needs the payments, Notifications need the payment result. We must decide who may write and read each table.
 
## Options
 
| Option | Pros | Cons |
|---|---|---|
| A. Shared database, any module reads and writes any table | Fastest to write at first | Modules are tightly coupled: a table change breaks many modules. Two modules can write the same data in different ways, which is dangerous for money |
| B. One database, each table has one owner module. Others use the owner's public interface | Keeps one transaction for wallet and payment (ADR-001). Clear responsibility. A table change affects only its owner | Needs discipline. Some calls go through an interface instead of a quick SQL join |
| C. Separate database per module | Strongest isolation | No single transaction across wallet and payment, so sagas are needed (rejected in ADR-001). More infrastructure |
 
## Decision
 
Option B.
 
- Only the owner module writes to its tables.
- Other modules get data through the owner's public service or query port, not by querying its tables directly.
- Database foreign keys between tables of different modules are allowed (for data integrity), but code does not join across modules.
- Workers (Notifications, Reconciliation) write only their own tables. They learn about payments from events (ADR-002) or from the Payment query port. They never change a payment state directly.
- `audit_logs` is append-only and written only through the AuditLog service.
 
**Ownership:**
 
| Owner module | Folder | Tables |
|---|---|---|
| Accounts and Wallet | `src/identity`, `src/wallet` | `users`, `wallets`, `ledger_entries` |
| Biller Catalog | `src/biller_catalog` | `billers`, `biller_services`, `service_fields` |
| Payment Processing | `src/payment` | `payments`, `payment_status_history`, `idempotency_records`, `refund_requests` |
| Fees and Commissions | `src/fees` | `fee_rules`, `limit_configs`, `commissions` |
| Notifications | `src/notifications` | `notifications` |
| Reconciliation | `src/reconciliation` | `settlement_records`, `reconciliation_reports`, `reconciliation_differences` |
| Shared | `src/shared` | `audit_logs`, `outbox_events` (if added) |
| Fraud Checks, Biller Integration | `src/fraud`, `src/biller_integration` | none (they use other modules' interfaces) |
 
**Notable cases:**
 
| Case | Rule |
|---|---|
| `limit_configs` (owned by Fees, used by Fraud checks) | Fraud reads limits through the Fees service. Admins edit them through Fees, with an audit record |
| Daily total, recent payment count, blocked status (used by Fraud checks) | Fraud gets them through the query ports of Payment and Accounts |
| `commissions` row vs commission ledger entry | Fees owns the `commissions` row. The money movement itself is a ledger entry written by Wallet |
| Reconciliation finds a difference | It only records it in `reconciliation_differences` for support. It does not change the payment (hard case 7). Confirming an Unknown payment is requested from Payment Processing |
| `outbox_events` (if added) | Written in the same transaction as the payment, then published by a relay (ADR-002) |
| Reports that need several modules (support search, admin daily totals) | Built from each module's query methods, not from joins across modules |
 
## Consequences
 
- **Clear ownership:** every table has one team member responsible, which also avoids merge conflicts.
- **Modifiability:** a table change touches one module.
- **Money safety:** only the Accounts and Wallet module writes `ledger_entries`, so balances come from one consistent source.
- Some data needs an extra interface call instead of a direct query.
- The rule is enforced by code review and folder structure, not by the database (one database user), so it needs discipline.
 
## Revisit when
 
A module needs its own database, or security rules require database permissions per module.
 