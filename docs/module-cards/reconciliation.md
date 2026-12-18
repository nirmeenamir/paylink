# Module card: Reconciliation (`src/reconciliation/`)

**Owner:** Nirmeen

| Field | Content |
|---|---|
| Stories covered | FR-26 (compare one biller's daily settlement CSV with PayLink payments, save the report and differences, and resolve only eligible `UNKNOWN` payments) |
| Use cases | `ReconciliationService.run(biller_code, day, csv_text)` parses settlement lines, matches payments, records differences and saves a report. `reconciliation-worker` publishes scheduled requests and processes `--run-now` requests. Its SQL resolver passes settled and not-settled UNKNOWN outcomes to Payment's `apply_biller_result` with the shared publisher. |
| ADR followed | ADR-002 (nightly reconciliation runs in a separate worker and requests are brokered); ADR-003 (owns `settlement_records`, `reconciliation_reports` and `reconciliation_differences`; payment data is accessed through the reconciliation payment directory/resolver adapter) |
| Public interface | `ReconciliationService.run(...)` returns `ReconciliationReport`. `HttpSettlementSource.fetch` reads `GET /_control/settlement`; `SqlPaymentDirectory` reads daily payment snapshots and `SqlPaymentResolver` resolves unknown outcomes. `build_reconciliation_service` wires these adapters. The worker consumes `reconciliation.requests` and publishes `reconciliation.requested` once per active biller for the previous UTC day. |
| Events in / out | Consumes `reconciliation.requested` messages from queue `reconciliation.requests`. The scheduler publishes `reconciliation.requested`. When reconciliation resolves an UNKNOWN payment, Payment publishes `PaymentCompleted` or `PaymentFailed` after commit; the notification worker consumes those payment events. |
| Tests | `tests/unit/reconciliation/`, `tests/integration/reconciliation/` and `tests/hard_cases/test_hc7_settlement_mismatch.py`; the resolver wiring and real-Payment UNKNOWN cases are covered by new integration tests. Broker serialization, worker and integration broker selections — 14 tests collected. |
| Patterns | Scheduled worker with payment-directory, resolver and settlement-source ports/adapters. |
| Known limitations | The production worker injects a RabbitMQ publisher, so settled UNKNOWN payments use Payment's completion path (charge and `PaymentCompleted`) and payments absent from settlement use its failure/refund path (release held funds and `PaymentFailed`). If the resolver is constructed without a publisher, `fail_unknown` remains unavailable and the report records manual review; the publisher-less `confirm_unknown` compatibility path still updates the row directly and must not be used by production workers. Settlement sources are the mock billers; production biller endpoints are not implemented. |
