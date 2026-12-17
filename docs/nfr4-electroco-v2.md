# NFR-4 measurement: ElectroCo API v2 change (PR #80)

**Requirement (NFR-4, Modifiability):** adding a new biller, or changing a biller's API, changes only the Biller Integration module and configuration.

**Target:** 0 changed files outside the Biller Integration module and configuration.

**Change measured:** ElectroCo API v2 (new field names, amounts in integer piasters, HMAC-SHA256 signature) behind `ELECTROCO_API_VERSION`.

**Base commit:** `e116bb7` (Merge pull request #78, before PR #80)
**Head commit:** `bc569c3` (Merge pull request #80 from `nirmeenamir/feat/electroco-v2`; commits `a788608` `test(red)` and `d6e10dc` `feat(green)`)
**Measured on:** 2026-12-17, on `origin/main` at `bc569c3`

## Command and output

```
$ python scripts/nfr4_changed_files.py --base e116bb7 --head bc569c3
Changed files: 4 (allowed: 3, outside: 1)
  OUTSIDE: tests/unit/test_electroco_v2.py
NFR-4 FAILED: changed files outside Biller Integration and configuration.
```

The script allows `src/biller_integration/`, `config/`, `.env.example` and `src/core/config.py`; every other path is counted as outside.

```
$ git diff --name-status e116bb7 bc569c3
M	src/biller_integration/config.py
M	src/biller_integration/electroco.py
M	src/biller_integration/factory.py
A	tests/unit/test_electroco_v2.py
```

## Files changed in the pull request

| File | Change | Lines | Area | Inside Biller Integration / configuration? |
|---|---|---|---|---|
| `src/biller_integration/electroco.py` | modified | +99 / -4 | Biller Integration | yes |
| `src/biller_integration/config.py` | modified | +6 / -0 | Biller Integration (biller settings) | yes |
| `src/biller_integration/factory.py` | modified | +1 / -3 | Biller Integration | yes |
| `tests/unit/test_electroco_v2.py` | added | +345 / -0 | New unit test for the adapter | no (test file) |

Total: 4 files changed, 451 insertions(+), 7 deletions(-).

## Count against the target

| Check | Result |
|---|---|
| Files changed in the pull request | 4 |
| Files changed in `src/biller_integration/` | 3 |
| Configuration files changed (`config/`, `.env.example`, `src/core/config.py`) | 0 |
| **Production code changed outside Biller Integration and configuration** | **0** |
| Files changed in any other module (`src/payment`, `src/wallet`, `src/identity`, `src/fees`, `src/fraud`, `src/biller_catalog`, `src/notifications`, `src/reconciliation`, `src/shared`, `src/workers`, `src/core`, `src/main.py`) | 0 |
| Existing test files modified | 0 |
| New test file outside the allowed paths (tests the ElectroCo adapter only) | 1 (`tests/unit/test_electroco_v2.py`) |
| Files changed in `docs/`, `mocks/`, `scripts/` | 0 |

The only file outside the allowed paths is the new unit test `tests/unit/test_electroco_v2.py` (it plays the v2 server with `httpx2.MockTransport` and imports only Biller Integration code, the unchanged Payment biller port and the shared error and money types). No existing test file was modified. The target of 0 changed files outside Biller Integration and configuration is met for production code; counting the new test file strictly gives 1 file outside.

## How the change stays inside the module

- The v2 field names (`meter_no`, `merchant_ref`, `amount_piasters`, `tx_id`, `result`, `error`), the pound-to-piaster conversion and the HMAC-SHA256 signing live in `_ElectroCoV2` inside `src/biller_integration/electroco.py`.
- Configuration: `electroco_v2_secret` was added to `BillerSettings` in `src/biller_integration/config.py` and is passed by `src/biller_integration/factory.py`. The version is selected by `ELECTROCO_API_VERSION` (default `v1`). `.env.example` already contained `ELECTROCO_API_VERSION`, `ELECTROCO_V2_SECRET` and `ELECTROCO_V2_CHECK_TIMESTAMP` before PR #80 (added 2026-12-11 in commits `939f851` and `3e483a2`), so PR #80 did not need to change any configuration file.
- The Payment port was not changed: `src/payment/ports/biller.py` and the rest of `src/payment` have 0 changed files; the adapter still returns the same `BillInquiryResult`, `BillerResult` and `Money`.

## Verification runs

On the same tree (`bc569c3`):

```
$ python -m pytest tests/unit/test_electroco_v2.py -q
30 passed

$ python -m pytest tests/unit/test_electroco.py tests/unit/test_electroco_v2.py tests/unit/test_aquaco.py tests/unit/test_topupnet.py tests/unit/test_biller_factory.py tests/unit/test_newco_adapter.py tests/unit/test_nfr7_biller_timeout.py -q
154 passed

$ python -m pytest -m "not integration and not load" -q
1060 passed, 63 deselected

$ ruff check .
All checks passed!
```

## Notes

- The ElectroCo mock in `mocks/electroco/app.py` still exposes only `/api/v1/...` endpoints; the v2 unit tests simulate the v2 server with `httpx2.MockTransport` following `docs/mock-contracts.md` section 4.
- HC8 (new biller) is the other half of NFR-4; its hard-case test `tests/hard_cases/test_hc8_new_biller.py` is still a skipped skeleton.
