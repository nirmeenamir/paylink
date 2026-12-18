# Module card: Reconciliation (`src/reconciliation/`)

**Owner:** Nirmeen

| Field | Content |
|---|---|
| Stories covered | FR-26 (compare one biller's daily settlement CSV with PayLink payments, save the report and differences, and resolve only eligible `UNKNOWN` payments) |
| Use cases | `ReconciliationService.run(biller_code, day, csv_text)` parses settlement lines, matches payments, records differences and saves a report. `reconciliation-worker` publishes scheduled requests and processes `--run-now` requests. |
| ADR followed | ADR-002 (nightly reconciliation runs in a separate worker and requests are brokered); ADR-003 (owns `settlement_records`, `reconciliation_reports` and `reconciliation_differences`; payment data is accessed through the reconciliation payment directory/resolver adapter) |
| Public interface | `ReconciliationService.run(...)` returns `ReconciliationReport`. `HttpSettlementSource.fetch` reads `GET /_control/settlement`; `SqlPaymentDirectory` reads daily payment snapshots and `SqlPaymentResolver` resolves unknown outcomes. `build_reconciliation_service` wires these adapters. The worker consumes `reconciliation.requests` and publishes `reconciliation.requested` once per active biller for the previous UTC day. |
| Events in / out | Consumes `reconciliation.requested` messages from queue `reconciliation.requests`. The scheduler publishes `reconciliation.requested`; the reconciliation service publishes no payment events. |
| Tests | `tests/unit/reconciliation/`, `tests/integration/reconciliation/` and `tests/hard_cases/test_hc7_settlement_mismatch.py` — 41 tests collected. Broker serialization, worker and integration broker selections — 14 tests collected. |
| Patterns | Scheduled worker with payment-directory, resolver and settlement-source ports/adapters. |
| Known limitations | `fail_unknown` raises `NotImplementedError`; `run` records `UNKNOWN_NOT_SETTLED` for manual review instead of aborting. `confirm_unknown` changes an `UNKNOWN` row directly to `COMPLETED`, bypassing Payment's state machine because its transition service is a stub. Other payment states are not changed. Settlement sources are the mock billers; production biller endpoints and automatic unknown-payment failure are not implemented. |
