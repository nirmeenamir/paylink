# ADR-003: Data ownership

Status: Proposed
Date: 2026-12-06

## Context
The system uses one PostgreSQL database with 17 tables (18 with
refund_requests). Several modules need data owned by others: Payment
needs the biller service and the fee, Reconciliation needs the payments,
Notifications need the payment result. We must decide who may write and
read each table.

## Options
| Option | Pros | Cons |
|---|---|---|
| A. Shared database, any module reads and writes any table | Fastest to write at first | Modules are tightly coupled: a table change breaks many modules. Two modules can write the same data in different ways, which is dangerous for money |
| B. One database, each table has one owner module. Others use the owner's public interface | Keeps one transaction for wallet and payment (ADR-001). Clear responsibility. A table change affects only its owner | Needs discipline. Some calls go through an interface instead of a quick SQL join |
| C. Separate database per module | Strongest isolation | No single transaction across wallet and payment, so sagas are needed (rejected in ADR-001). More infrastructure |

## Decision
Option B.
1. Only the owner module writes to its tables.
2. Other modules read through the owner's public interface (service
   or port), not by querying its tables directly.
3. Database foreign keys between tables of different modules are allowed
   (for data integrity), but code does not join across modules.
4. Workers (Notifications, Reconciliation) write only their own tables.
   They learn about payments from events (ADR-002) or from the Payment
   read interface. They never change a payment state directly.
5. audit_logs is append-only and written only through the AuditLog service.

Ownership:
| Owner module | Tables |
|---|---|
| Accounts and Wallet | users, wallets, ledger_entries |
| Biller Catalog | billers, biller_services, service_fields |
| Payment Processing | payments, payment_status_history, idempotency_records, refund_requests |
| Fees and Commissions | fee_rules, limit_configs, commissions |
| Notifications | notifications |
| Reconciliation | settlement_records, reconciliation_reports, reconciliation_differences |
| Shared | audit_logs |

Notable cases:
| Case | Rule |
|---|---|
| limit_configs (owned by Fees, used by Fraud checks) | Fraud reads limits through the Fees interface; admins edit them through Fees, with an audit record |
| commissions row vs commission ledger entry | Fees owns the commissions row. The money movement itself is a ledger entry written by Wallet |
| Reconciliation finds a difference | It only records it in reconciliation_differences for support. It does not change the payment (hard case 7). Confirming an Unknown payment is requested from Payment Processing |

## Consequences
+ Clear ownership: every table has one team member responsible, which
  also avoids merge conflicts.
+ Modifiability: a table change touches one module.
+ Money safety: only Wallet writes ledger_entries, so balances come from
  one consistent source.
- Some data needs an extra interface call instead of a direct query.
- The rule is enforced by code review and folder structure, not by the
  database (one database user), so it needs discipline.