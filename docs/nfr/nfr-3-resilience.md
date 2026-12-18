# NFR-3 Resilience evidence

## Target

> In a one-minute automated test, send 30 payment requests to each of two
> healthy billers while a third biller is unavailable. All requests to the
> healthy billers complete successfully. Requests to the unavailable biller
> become Unknown after 10 seconds, and their funds remain held.
>
> An SMS provider outage does not prevent a payment from completing.

## Method

`tests/nfr/test_nfr3_resilience.py` is marked `integration`, matching the
repository's pytest marker convention. It creates the real ElectroCo, AquaCo,
TopUpNet, and SMS mock apps in-process and uses `httpx2.ASGITransport`, as HC5
does. It calls the real biller adapters and `NotificationService`; it does not
fake those implementations.

The biller test has two cases. Each sends 30 concurrent requests to each of the
two healthy billers (60 healthy requests per case) while the third biller is
unavailable. The AquaCo case uses a 0.5-second dropped response, then asserts
the healthy requests finish before that delay and the adapter returns
`TIMEOUT`. The SMS case puts the SMS mock in down mode and checks that
`NotificationService.handle()` raises no exception and leaves the SMS
notification `UNDELIVERED` after four attempts. HC5 is run separately for its
broader notification assertions.

Commands:

```powershell
& .\.venv\Scripts\python.exe -m pytest tests/nfr -q
& .\.venv\Scripts\python.exe -m pytest tests/hard_cases/test_hc5_sms_down.py -q
```

## Environment

- Project `.venv`: Python 3.14.7.
- Tests ran in-process on Windows 11 Pro; Intel Core i7-9850H; 12 logical
  cores; 16,986,128,384 bytes RAM.
- No Docker or external biller/SMS network was used for these tests.

## Results

| Criterion / test | Measured result | Verdict |
|---|---|---|
| Healthy biller adapters during an unavailable biller | 2 down-biller cases; 60 successful healthy-biller results per case; AquaCo case completed before its 0.5-second simulated delay | PASS at adapter level |
| Unavailable biller becomes persisted `UNKNOWN` after 10 seconds and funds remain held | Not exercised by this file (adapter-level); covered by `tests/hard_cases/test_hc2_biller_timeout.py::test_hc2_biller_timeout` | NOT MEASURED here (covered by HC2) |
| SMS outage does not raise from `NotificationService.handle()` | Handle returned; SMS notification was `UNDELIVERED` after 4 attempts | PASS at notification-service level |
| Payment completes while SMS is unavailable | HC5 verifies the payment subscriber callback is invoked before notification handling; the HTTP payment path is exercised in `docs/demo-flow.md` | PASS at HC5 level; HTTP path in the demo flow |
| NFR-3 test suite | 3 passed | PASS for the tests above, not for unmeasured payment-level criteria |
| HC5 suite | 3 passed | PASS for HC5 assertions |

`PAYMENT_FLOW_READY=yes` since PR #91 and PR #94: registration/login, wallet
top-up and the payment inquiry/payment/refund routes are mounted and
implemented, and the full payment path runs through the HTTP API (see
`docs/demo-flow.md` and `docs/nfr/nfr-2-performance.md`). The NFR-3 tests in
this file still exercise the adapters and `NotificationService` in-process.

## Limitations

The biller tests are adapter-level and in-process. The AquaCo delay is 0.5
seconds, not the requirement's 10-second payment timeout. The tests in this
file do not prove at this level that a payment transitions to `UNKNOWN`, that
funds remain held, or that a complete payment succeeds during an SMS outage;
those payment-level paths are covered by the hard cases (HC2, HC3, HC5), the
integration event-flow test and `docs/demo-flow.md`. No real network latency or
external provider was measured.

**Owner/Reviewer: Nirmeen / Habiba**
