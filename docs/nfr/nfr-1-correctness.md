# NFR-1 Correctness evidence

## Target

> The system never charges a customer twice for the same payment and never lets a wallet balance go below zero, even with duplicate requests, duplicate callbacks or simultaneous requests.
>
> 0 double charges and 0 negative balances in the duplicate and concurrency tests.

## Method

The duplicate and concurrency cases are covered by the hard-case tests
`tests/hard_cases/test_hc1_idempotency.py`, `tests/hard_cases/test_hc4_concurrent_payments.py`
and `tests/hard_cases/test_hc6_duplicate_callback.py`, run on PostgreSQL in the
CI integration job.

The NFR's load measurement ("100 parallel requests on one wallet, then a check
that the balance computed from the ledger is not negative") is
`tests/nfr/test_nfr1_correctness.py::test_nfr1_100_parallel_payments_never_make_the_balance_negative`.
It creates one customer with a 1,000.00 EGP wallet and one ElectroCo service
(fee 2.50 EGP), then starts 100 `create_payment` calls with unique idempotency
keys and references, released together by an `asyncio.Barrier(100)`. Each call
uses its own session. The test then checks the payment states, the number of
payments, the biller calls, the published `PaymentCompleted` events, the wallet
balances and the ledger entries.

Command (against a temporary PostgreSQL database; in CI the integration job
runs the same test with `TEST_DATABASE_URL`):

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://paylink@127.0.0.1:55440/paylink_test"
python -m pytest tests/nfr/test_nfr1_correctness.py -q
```

## Environment

- Host: Windows 11 Pro; Python 3.12; PostgreSQL 18 (temporary local cluster).
- The test was run locally with the Windows selector event loop because psycopg
  async is not supported on the default Proactor event loop on Windows.

## Results

| Check | Result | Verdict |
|---|---|---|
| 100 parallel payments on one 1,000.00 wallet (350.00 bill + 2.50 fee each) | 2 `COMPLETED`, 98 `REJECTED` (insufficient funds); 100 payment rows; 2 biller calls; 2 `PaymentCompleted` events | PASS |
| Negative balance | Available balance 295.00 EGP, held balance 0.00 EGP; ledger has 2 `CHARGE` entries (-700.00), 4 `HOLD` entries and no `HOLD_RELEASE` | PASS (0 negative balances) |
| Double charge (HC1) | `test_hc1_idempotency`: one payment, one charge, second request returns the first result | PASS |
| Concurrent payments, balance covers one (HC4) | `test_hc4_concurrent_payments`: one `COMPLETED`, one `REJECTED`, balance never negative | PASS |
| Duplicate callback (HC6) | `test_hc6_duplicate_callback`: payment completes once, second callback ignored and logged | PASS |
| NFR-1 test repeated locally | 4 runs, all passed | PASS |

All three hard cases pass in the CI integration job on PostgreSQL (76 passed in
the last integration run before this document).

## Limitations

- The NFR-1 test calls the Payment service directly (`create_payment`) with a
  fake biller adapter and an in-memory audit log; it does not go through the
  HTTP API. The HTTP payment path is exercised by `docs/demo-flow.md` and the
  full-path load run in `docs/nfr/nfr-2-performance.md`.
- The test uses 100 unique requests on one wallet; it does not repeat the same
  idempotency key 100 times (that duplicate case is HC1).

**Owner/Reviewer: Habiba / Abdallah**
