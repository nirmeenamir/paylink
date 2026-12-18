# PayLink Mock Biller Contracts

Version 1.8 - Phase 2 - owner: Nirmeen (writes the mocks) - main reader: Sama (writes the adapters)

This file is the single agreement between the mock servers in `mocks/` and the adapters in `biller_integration/`.
The brief only describes the billers' behaviour. The field names, paths and codes below are **our own design decisions**.
If something must change, open a Pull Request on this file and get Sama's approval first, because the adapters depend on it.

## 0. Rules for every mock

- **Money.** Never floats.
  - ElectroCo v1, AquaCo and TopUpNet send amounts as **decimal strings in pounds with two digits** (`"350.00"`).
  - ElectroCo v2 sends amounts as **integers in piasters** (`35000`).
  - The adapter converts at its edge. The rest of PayLink only sees `Decimal` EGP.
- **Amount sent to a biller** is the bill amount only, never PayLink's service fee.
- **`reference`** is the PayLink payment reference (example `PL-20261210-000123`, at most 64 characters). Billers treat it as opaque.
- **Idempotent by reference.** Sending the same reference twice returns the same result and records one payment.
- **Business result vs HTTP status.** A business refusal is a normal answer (HTTP 200 with a refusal status). HTTP 400 means a malformed request. HTTP 404 means an unknown meter or an unknown reference. HTTP 503 means the biller is down.
  One exception: TopUpNet `refuse` mode answers `400 OPERATOR_REJECTED` (section 6.2). The adapter tells it apart from `INVALID_PHONE` by `error_code`.
- **Time.** All timestamps are ISO 8601 in UTC, for example `2026-12-10T09:30:00Z`.
- **No real data.** Names, meters and phones in this file are fake.
- **No authentication on `/_control/*`.** This is intentional: the mocks are for local development and tests only. Their ports must never be exposed outside the developer machine or the compose network.

## 1. Services, ports and environment variables

| Mock | Compose service | Port | Protocol |
|---|---|---|---|
| ElectroCo (v1 and v2 on the same server) | `electroco-mock` | 9001 | REST, JSON |
| AquaCo | `aquaco-mock` | 9002 | XML over HTTP (SOAP-style) |
| TopUpNet | `topupnet-mock` | 9003 | REST, JSON, asynchronous callback |
| SMS provider | `sms-mock` | 9004 | REST, JSON |

Inside docker compose the app reaches a mock by service name (`http://electroco-mock:9001`). From the host use `http://localhost:9001`.

In `docker-compose.yml` the mock ports are published on `127.0.0.1` only (`127.0.0.1:9001:9001` and so on), as required by section 0.

Variables to add to `.env.example` (dummy values only):

```
ELECTROCO_BASE_URL=http://electroco-mock:9001
ELECTROCO_API_VERSION=v1
ELECTROCO_V2_SECRET=change_me_dev_only
AQUACO_BASE_URL=http://aquaco-mock:9002
TOPUPNET_BASE_URL=http://topupnet-mock:9003
TOPUPNET_CALLBACK_URL=http://app:8000/callbacks/topupnet
SMS_BASE_URL=http://sms-mock:9004
AQUACO_FAST=false
ELECTROCO_V2_CHECK_TIMESTAMP=true
```

`ELECTROCO_API_VERSION` is the only switch the app needs for the v2 change request (adapter code and config only).
`TOPUPNET_CALLBACK_URL` is the URL PayLink sends to TopUpNet. The callback endpoint is `POST /callbacks/topupnet` (decided by Sama; implemented in `src/biller_integration/routes.py`).
`AQUACO_FAST=true` makes AquaCo answer instantly (section 5). Use it for automated tests and the load test. A runtime `normal_delay_seconds` value overrides it.
`ELECTROCO_V2_CHECK_TIMESTAMP=false` turns off only the 300 second timestamp check of ElectroCo v2 (section 4.2). The signature check always stays on.

## 2. Behaviour shared by all mocks

### 2.1 Health check

`GET /health` returns `200 {"status":"ok"}`. Used by the compose healthchecks. It always works, even in `down` mode.

### 2.2 Control API (used by tests and the demo)

The control endpoints are never affected by the behaviour mode.

| Endpoint | Purpose |
|---|---|
| `POST /_control/behavior` | Set how the business endpoints behave. Body below. |
| `POST /_control/reset` | Back to `normal`, clear the request log and the recorded payments. |
| `GET /_control/requests` | List of business requests received: `received_at`, `method`, `path`, `body`, `reference`, `response_status`. Every request is logged, also those answered `503` in `down` mode and those that got no answer (`response_status` is `null`). Hard case 5 counts the SMS retries with this log. |
| `GET /_control/settlement?date=YYYY-MM-DD` | The biller's settlement CSV (section 8). |
| `POST /_control/settlement/tamper` | Add, remove or change lines in the settlement file of one date (section 8). |
| `DELETE /_control/settlement/tamper` | Remove all tamper rules. |

`POST /_control/behavior` body (every field except `mode` is optional):

```json
{"mode": "drop_response", "recorded_result": "paid", "hang_seconds": 30}
```

| `mode` | Is the payment recorded? | What PayLink sees | What a later status query returns |
|---|---|---|---|
| `normal` | yes | normal answer | `PAID` |
| `delay` | **yes, recorded before the wait** | normal answer after `delay_seconds` (default 12). PayLink times out at 10 s, so it never sees it | `PAID` (late confirmation) |
| `drop_response` | **yes**, as `recorded_result` (`paid` by default, or `refused`) | **no answer**: the mock holds the connection for `hang_seconds` (default 30, must be above PayLink's 10 s timeout), then closes it without sending anything (or returns an empty `504`) | `PAID`, or `REFUSED` |
| `drop_request` | **no** | same: no answer | `404 NOT_FOUND` |
| `refuse` | yes, as refused | refusal with `error_code` (each biller has a default) | `REFUSED` |
| `down` | no | `503 {"error_code":"SERVICE_UNAVAILABLE"}` | `503` (status queries are down too) |

Other fields:

| Field | Used by | Meaning |
|---|---|---|
| `delay_seconds` | `delay` | Wait before answering. Default 12. |
| `hang_seconds` | `drop_response`, `drop_request` | How long to hold the connection before closing it. Default 30. |
| `recorded_result` | `drop_response` | `paid` (default) or `refused`. |
| `error_code` | `refuse`, and `drop_response` with `refused` | Refusal code. Default depends on the biller. |
| `applies_to` | `delay` | `payments` (default) or `all` (also slows inquiries and status queries). |
| `normal_delay_seconds` | AquaCo only | Fixed normal delay. `0` = instant. `null` = back to random 2 to 4 s. |

The `delay`, `drop_response`, `drop_request` and `refuse` modes apply to **payment creation only**. Inquiries and status queries answer normally, so PayLink's Unknown retries can learn the real result. `down` always affects every business endpoint, including status queries.
The mode stays until the next `behavior` call or `reset`. Changing the behavior does **not** delete recorded payments or the request log; only `reset` does. TopUpNet has extra options (section 6).

**Implementation note.** In `delay` mode PayLink closes the connection after 10 s, but the mock must keep running: it records the payment before the wait and must not crash or discard it when the client disconnects. Hard case 2 depends on this.
How the connection ends in `drop_response` and `drop_request` does not matter to PayLink: its 10 s timeout fires first, so after `hang_seconds` the mock may simply return an empty `504`.

**Status words.** The "status query" column above uses ElectroCo's words. AquaCo answers `Status` = `PAID`, `REFUSED` or `NOT_FOUND` (section 5.3). TopUpNet answers `SUCCESS`, `FAILED` or `PENDING` (a recorded top-up is `PENDING` until `callback_delay_seconds` have passed, then it shows its final result `SUCCESS` or `FAILED`, **even when no callback is sent** because `callback_result` is `none`) and `404 NOT_FOUND` (section 6.3). TopUpNet also handles the `refuse` mode differently from the table above (section 6.2).

## 3. ElectroCo v1 (electricity, REST, JSON)

Normal speed: under 1 second. Base path `/api/v1`.

### 3.1 Bill inquiry

`POST /api/v1/bills/inquiry`

```json
{"meter_number": "10000001"}
```

Answer `200`:

```json
{
  "meter_number": "10000001",
  "customer_name": "Test Customer One",
  "bill_id": "EC-BILL-0001",
  "amount_due": "350.00",
  "currency": "EGP"
}
```

Unknown meter: `404 {"error_code": "METER_NOT_FOUND"}`. Missing or invalid field: `400 {"error_code": "INVALID_REQUEST"}`.

### 3.2 Payment

`POST /api/v1/payments`

```json
{"reference": "PL-20261210-000123", "meter_number": "10000001", "amount": "350.00"}
```

Paid, `200`:

```json
{"status": "PAID", "reference": "PL-20261210-000123", "biller_transaction_id": "EC-TX-000001"}
```

Refused, `200`:

```json
{"status": "REFUSED", "reference": "PL-20261210-000123", "error_code": "AMOUNT_MISMATCH"}
```

Refusal codes: `AMOUNT_MISMATCH` (amount differs from `amount_due`), `BILL_ALREADY_PAID`, `METER_SUSPENDED` (default in `refuse` mode).
Unknown meter on payment: `404 {"error_code": "METER_NOT_FOUND"}`. Missing field, bad amount format or a reference over 64 characters: `400 {"error_code": "INVALID_REQUEST"}`.

### 3.3 Payment status (used by the Unknown retries)

`GET /api/v1/payments/{reference}`

- Known payment: `200 {"status": "PAID", "reference": "...", "biller_transaction_id": "..."}` (or `REFUSED`).
- Never received: `404 {"status": "NOT_FOUND", "reference": "..."}`.

Status queries and inquiries are not affected by `delay`, `drop_response`, `drop_request` or `refuse` (section 2.2). Only `down` stops them.

## 4. ElectroCo v2 (the change request)

Same server, base path `/api/v2`. The business meaning is the same. Three things change: field names, money unit, signature.

### 4.1 Field mapping

| Meaning | v1 | v2 |
|---|---|---|
| Meter | `meter_number` | `meter_no` |
| Our reference | `reference` | `merchant_ref` |
| Amount due | `amount_due` (string, pounds) | `amount_due_piasters` (integer) |
| Amount to pay | `amount` (string, pounds) | `amount_piasters` (integer) |
| Result | `status` | `result` |
| Biller transaction id | `biller_transaction_id` | `tx_id` |
| Error | `error_code` | `error` |

Paths: `/api/v2/bills/inquiry`, `/api/v2/payments`, `/api/v2/payments/{merchant_ref}`.

Example v2 payment request and answer:

```json
{"merchant_ref": "PL-20261210-000123", "meter_no": "10000001", "amount_piasters": 35000}
```

```json
{"result": "PAID", "merchant_ref": "PL-20261210-000123", "tx_id": "EC-TX-000001"}
```

Other v2 answers (same HTTP statuses as v1, only the field names change): the inquiry answer, a refusal, and the status of a reference that was never received (`404`):

```text
{"meter_no": "10000001", "customer_name": "Test Customer One", "bill_id": "EC-BILL-0001", "amount_due_piasters": 35000, "currency": "EGP"}
{"result": "REFUSED", "merchant_ref": "PL-20261210-000123", "error": "AMOUNT_MISMATCH"}
{"result": "NOT_FOUND", "merchant_ref": "PL-20261210-000123"}
```

Unknown meter: `404 {"error": "METER_NOT_FOUND"}`. Invalid request: `400 {"error": "INVALID_REQUEST"}`.

### 4.2 Signature (every v2 request)

Headers:

```
X-Timestamp: <unix seconds>
X-Signature: <hex HMAC-SHA256 of  X-Timestamp + "." + raw request body, key = ELECTROCO_V2_SECRET>
```

For `GET` the body is the empty string. Python reference:

```python
import hmac, hashlib
signature = hmac.new(secret.encode(), f"{timestamp}.".encode() + body_bytes, hashlib.sha256).hexdigest()
```

Test vector (compact JSON body, development-only secret):

```
secret = change_me_dev_only
timestamp = 1765359000
body = {"merchant_ref":"PL-20261210-000123","meter_no":"10000001","amount_piasters":35000}
signature = 7f66b5057a7945d5ce8cc648252f1c85a92673272817e96fd6739b5e0ca81726
```

- Missing or wrong signature: `401 {"error": "INVALID_SIGNATURE"}`.
- Timestamp more than 300 seconds from the mock's clock: `401 {"error": "TIMESTAMP_EXPIRED"}`.
- **The adapter must put the real system time in `X-Timestamp`, never the fake clock of the tests** (the fake clock is for business rules such as velocity, retries and promotion dates). Otherwise every request fails with `TIMESTAMP_EXPIRED`. If a test must use a fake time, start the mock with `ELECTROCO_V2_CHECK_TIMESTAMP=false`.
- v1 paths keep working, so we can test both versions.

## 5. AquaCo (water, XML over HTTP)

Single endpoint: `POST /soap/water`, `Content-Type: text/xml`. The operation is the first element inside `Body`.
Normal speed: **random 2 to 4 seconds** by default, below the 10 second PayLink timeout.
This would slow the tests and ruin the load-test numbers, so it can be switched off in two ways: the environment variable `AQUACO_FAST=true` (instant answers from startup), or at runtime `{"normal_delay_seconds": 0}` in `POST /_control/behavior` (any other number is a fixed delay, `null` returns to random 2 to 4).
Use fast mode for automated tests and the load test, and write in the report which setting was used. The demo uses the default.

### 5.1 GetBill

Request:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:aqua="http://aquaco.example/water">
  <soapenv:Body>
    <aqua:GetBillRequest>
      <aqua:SubscriberCode>20000001</aqua:SubscriberCode>
    </aqua:GetBillRequest>
  </soapenv:Body>
</soapenv:Envelope>
```

Response:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:aqua="http://aquaco.example/water">
  <soapenv:Body>
    <aqua:GetBillResponse>
      <aqua:ResultCode>0000</aqua:ResultCode>
      <aqua:ResultMessage>OK</aqua:ResultMessage>
      <aqua:SubscriberName>Test Subscriber One</aqua:SubscriberName>
      <aqua:BillNumber>AQ-BILL-0001</aqua:BillNumber>
      <aqua:BillAmount>120.50</aqua:BillAmount>
    </aqua:GetBillResponse>
  </soapenv:Body>
</soapenv:Envelope>
```

### 5.2 PayBill

Request body element:

```xml
<aqua:PayBillRequest>
  <aqua:SubscriberCode>20000001</aqua:SubscriberCode>
  <aqua:BillNumber>AQ-BILL-0001</aqua:BillNumber>
  <aqua:PaidAmount>120.50</aqua:PaidAmount>
  <aqua:TransactionRef>PL-20261210-000124</aqua:TransactionRef>
</aqua:PayBillRequest>
```

Response body element:

```xml
<aqua:PayBillResponse>
  <aqua:ResultCode>0000</aqua:ResultCode>
  <aqua:ResultMessage>OK</aqua:ResultMessage>
  <aqua:AquaTransactionId>AQ-TX-000001</aqua:AquaTransactionId>
</aqua:PayBillResponse>
```

A payment **above** the bill amount is rejected (`4002`). A payment equal to or below it is accepted. The mock does not check `BillNumber`.

### 5.3 GetPaymentStatus

Request element `aqua:PaymentStatusRequest` with `aqua:TransactionRef`. Response element `aqua:PaymentStatusResponse` with `ResultCode`, `ResultMessage` and `Status` (`PAID`, `REFUSED` or `NOT_FOUND`). When `Status` is `PAID`, the response also has `AquaTransactionId` (added in v1.7). An unknown reference is **not** an error: the answer is `ResultCode` `0000` with `Status` `NOT_FOUND`.

### 5.4 Result codes

| Code | Name | When |
|---|---|---|
| `0000` | OK | Success |
| `4001` | SUBSCRIBER_NOT_FOUND | Unknown subscriber code |
| `4002` | AMOUNT_EXCEEDS_BILL | Paid amount above the bill |
| `4003` | BILL_ALREADY_PAID | Bill was paid before |
| `4004` | PAYMENT_REJECTED | Default in `refuse` mode |
| `5000` | INTERNAL_ERROR | Server problem |

Every result code in this table, including `4001`, is returned with HTTP 200 inside the XML answer. Only malformed XML (HTTP 400) and `down` mode (HTTP 503) use other HTTP statuses.

## 6. TopUpNet (mobile top-up, REST, asynchronous)

PayLink sends the request, gets `ACCEPTED` at once, and TopUpNet calls PayLink back later with the final result.
There is **no bill inquiry** for TopUpNet (as in the brief): the customer chooses the amount, and PayLink calculates its fee on that amount.

### 6.1 Create top-up

`POST /api/topup`

```json
{
  "reference": "PL-20261210-000125",
  "phone_number": "01012345678",
  "amount": "50.00",
  "callback_url": "http://app:8000/callbacks/topupnet"
}
```

Answer `202`:

```json
{"status": "ACCEPTED", "reference": "PL-20261210-000125", "topupnet_id": "TN-000001"}
```

Invalid phone (must be 11 digits, `010`, `011`, `012` or `015`): `400 {"error_code": "INVALID_PHONE"}`.
Amount zero, negative or not a decimal string: `400 {"error_code": "INVALID_REQUEST"}`.
The mock accepts any other amount above zero (the limits belong to PayLink) and calls the `callback_url` it received in the request, not the environment variable.

### 6.2 Callback (TopUpNet calls PayLink)

`POST <callback_url>`

```json
{
  "reference": "PL-20261210-000125",
  "topupnet_id": "TN-000001",
  "status": "SUCCESS",
  "timestamp": "2026-12-10T09:33:00Z"
}
```

`status` is `SUCCESS` or `FAILED`. A failed callback also has `"error_code": "OPERATOR_REJECTED"`.
The mock tries each callback once and logs a failure if PayLink does not answer 2xx. PayLink must answer `200` quickly, also for duplicates.
The callback has no signature in this phase (team decision).

Extra controls in `POST /_control/behavior` for this mock:

| Field or mode | Meaning |
|---|---|
| `callback_delay_seconds` | Wait before the callback. Default 3 (tests). Use 60 to 180 for the demo. |
| `callback_result` | `success` (default), `failed`, or `none` (no callback at all, so only the status query or the settlement file can resolve the payment). |
| `mode: "duplicate_callback"` | Send the same callback **twice**. The `202` answer is normal. |
| `mode: "drop_response"` | The top-up is recorded but the `202` never arrives. The callback is still sent after `callback_delay_seconds`, unless `callback_result` is `none`. |
| `mode: "drop_request"` | Nothing is recorded, no answer, no callback. |
| `mode: "refuse"` | TopUpNet refuses **at once**: `400 {"error_code": "OPERATOR_REJECTED"}` (or the given `error_code`), nothing is recorded, no callback. For a refusal that comes **later**, keep `mode: "normal"` and set `callback_result: "failed"`. |

### 6.3 Status query

`GET /api/topup/{reference}`: `200 {"status": "PENDING | SUCCESS | FAILED", "reference": "...", "topupnet_id": "..."}`, or `404 {"status": "NOT_FOUND"}`.

## 7. SMS provider mock

### 7.1 Send

`POST /sms/send`

```json
{"to": "01012345678", "message": "Your payment of 350.00 EGP was completed.", "reference": "PL-20261210-000123"}
```

Answer `200`: `{"status": "SENT", "message_id": "SMS-000001"}`.

`down` mode returns `503 {"error_code": "SERVICE_UNAVAILABLE"}` (hard case 5).

### 7.2 Inspect

`GET /sms/messages` lists the messages the mock accepted (`message_id`, `to`, `message`, `reference`, `received_at`). It is an inspection endpoint: it works in every mode, like `/_control/*`.
Modes: `normal`, `delay`, `down`.

## 8. Settlement files

Each biller mock builds its own daily file from the payments it **actually received**, as a real biller would.

`GET /_control/settlement?date=2026-12-10` returns a CSV (UTF-8, header line first):

```
biller_code,biller_transaction_id,reference,amount,status,paid_at
ELECTROCO,EC-TX-000001,PL-20261210-000123,350.00,PAID,2026-12-10T09:30:00Z
```

- `biller_code` is `ELECTROCO`, `AQUACO` or `TOPUPNET`.
- `amount` is always decimal pounds with two digits, even for ElectroCo v2.
- `status` is always `PAID` (the file lists payments the biller received). Payments the mock recorded as refused (`refuse`, or `drop_response` with `refused`) are **not** in the file. Payments never received (`drop_request`, `down`) are not in it either. For TopUpNet, only `SUCCESS` top-ups are in the file: `FAILED` ones (counted as refused) and `PENDING` ones are not.
- `date` is a **UTC** date. Cairo time is UTC+2 in winter, so a payment made after 22:00 in Cairo appears in the file of the next UTC day. Reconciliation compares by UTC date.
- Suggested file name when PayLink stores it: `settlement_<BILLER_CODE>_<YYYY-MM-DD>.csv`.
- Matching key for reconciliation: `biller_transaction_id`, then `reference`.

Tamper (used for hard case 7 and the demo): `POST /_control/settlement/tamper`

```json
{
  "date": "2026-12-10",
  "add": [{"biller_transaction_id": "EC-TX-999999", "reference": "PL-20261210-000200", "amount": "350.00"}],
  "remove": ["PL-20261210-000123"],
  "change_amount": {"PL-20261210-000124": "119.50"}
}
```

The rules apply to **every** request for that `date` until `POST /_control/reset` or `DELETE /_control/settlement/tamper`, not only to the next file. So reconciliation can be run twice with the same result.
A line added with `add` gets `paid_at` = `<date>T12:00:00Z` unless the line has its own `paid_at`. The mock fills in `biller_code` and `status` (`PAID`) itself.

To test "the file lists a payment PayLink has as Failed", add a line with the reference of a payment PayLink marked Failed.
NetCo (daily batch CSV) is optional and is not part of these mocks yet.

## 9. Test data

Bills are **reusable**: paying a bill does not mark it as paid, so tests and the load test can pay the same meter many times with different references. Only the fixtures marked "always paid" or "suspended" refuse.
The mock does **not** enforce PayLink's own limits (5 and 10,000 per payment, daily limits). Those belong to PayLink's fraud checks.

ElectroCo meters:

| Meter | Bill (EGP) | Use |
|---|---|---|
| `10000001` | 350.00 | main happy path |
| `10000002` | 80.00 | second customer, small bill |
| `10000003` | 200.00 | `METER_SUSPENDED` on payment |
| `10000004` | 6000.00 | above the basic daily limit (5,000), below the single-payment maximum |
| `10000005` | 10000.00 | exactly the single-payment maximum (allowed: the limit is checked on the bill amount) |
| `10000006` | 10500.00 | above the single-payment maximum (rejected either way) |
| `10000007` | 5.00 | exactly the minimum (allowed) |
| `10000008` | 4.99 | below the minimum (rejected: the limit is checked on the bill amount, not on the total with the fee) |
| `10000009` | 9000.00 | verified daily limit (30,000): three payments pass (27,000, or 27,007.50 with fees) and the fourth is over, whether or not fees count |
| `10000010` | 150.00 | always paid: `BILL_ALREADY_PAID` on payment |
| `99999999` | none | `METER_NOT_FOUND` |

AquaCo subscribers:

| Subscriber | Bill (EGP) | Use |
|---|---|---|
| `20000001` | 120.50 | happy path |
| `20000002` | 90.00 | always paid: `BILL_ALREADY_PAID` |
| `29999999` | none | `SUBSCRIBER_NOT_FOUND` |

To test `AMOUNT_EXCEEDS_BILL`, pay more than the bill with any subscriber.

TopUpNet phones (the amount is chosen by the customer, so min and max can be tested with the amount sent):

| Phone | Result |
|---|---|
| `01012345678` | accepted |
| `12345` | `INVALID_PHONE` |

## 10. Which control produces which hard case

| Hard case | Mock | Control call |
|---|---|---|
| 2. ElectroCo takes 12 seconds | ElectroCo | `{"mode": "delay", "delay_seconds": 12}` |
| 3. AquaCo refuses with an error code | AquaCo | `{"mode": "refuse", "error_code": "4004"}` |
| 5. SMS provider is down | SMS | `{"mode": "down"}` |
| 6. TopUpNet calls the callback twice | TopUpNet | `{"mode": "duplicate_callback"}` |
| 7. Settlement lists a Failed payment | any biller | `POST /_control/settlement/tamper` with `add` |
| Resilience (one biller down) | any biller | `{"mode": "down"}` |

Hard cases 1, 4 and 8 do not need a mock control.

### Unknown outcomes (state machine, section 2.5 of the brief)

In hard case 2 the payment becomes Unknown. Whether it later becomes Completed or Failed depends on what the biller recorded:

| Path to test | Mock setup | What the status query returns |
|---|---|---|
| Unknown to Completed (late confirmation) | `delay` 12 s, or `drop_response` with `recorded_result: "paid"` | `PAID` |
| Unknown to Failed (late refusal) | `drop_response` with `recorded_result: "refused"` | `REFUSED` |
| Unknown to Failed (biller never received it) | `drop_request` | `404 NOT_FOUND` (AquaCo: `Status` = `NOT_FOUND`) |
| Unknown stays Unknown (queries fail too) | `drop_response`, make the payment, then switch to `down` | `503` |

Habiba and Sama should test both the "recorded" and the "not recorded" paths. The settlement file of the "recorded" paths lists the payment; the file of `drop_request` does not. Covered by `tests/unit/payment/services/test_unknown_paths.py` (recorded paid, recorded refused, not recorded, and status queries failing).

## 11. Open points

- ~~Final path of the TopUpNet callback endpoint in the app~~ — resolved: `POST /callbacks/topupnet` (§12.6).
- ~~Refusal rules differ on purpose, but they are **our decision, not the brief's**~~ — resolved (Sama, 2026-12-18): keep them different. ElectroCo refuses any amount different from the bill (`AMOUNT_MISMATCH`); AquaCo refuses only an amount above the bill (`4002 AMOUNT_EXCEEDS_BILL`) and accepts equal or lower amounts. Each adapter maps its biller's rule to the standard `BillerResult`, so Payment does not depend on the difference.
- ~~What the single-payment limits (5 and 10,000) and the daily limit apply to: the **bill amount** or the **total with the service fee**~~ — resolved (Sama, 2026-12-18): **bill amount** (before the service fee), matching Payment's limit check and Fraud's daily total. Meter `10000005` (10,000.00) is allowed and meter `10000008` (4.99) is rejected; the "Use" column above is updated.
- ~~How many SMS requests hard case 5 expects in `/_control/requests`~~ — resolved: 4 (initial attempt plus 3 retries), written in `tests/hard_cases/test_hc5_sms_down.py` (§12.6).
- ~~Business day for the daily limit: Cairo midnight or UTC~~ — resolved (Sama, 2026-12-18): **UTC calendar day** (00:00 UTC to 00:00 UTC), matching `Payment.created_at`, `total_paid_on` and the UTC settlement dates. Tests with the fake clock use the same UTC day.
- Real timing of the TopUpNet callback in the demo: Nirmeen sets it with `callback_delay_seconds`.

## 12. Implementation decisions (v1.8)

These points were not fixed in v1.6. They describe how the mocks in `mocks/` behave, and adapters and tests may rely on them.

v1.8: ElectroCo v2 implemented; decisions in 12.1/12.2.

### 12.1 All mocks

- `POST /_control/behavior` replaces the whole mode: a field that is not sent goes back to its default (`delay_seconds` 12, `hang_seconds` 30, `recorded_result` `paid`, `error_code` the biller's default, `applies_to` `payments`).
- Three settings are sticky and change only when their key is sent: `normal_delay_seconds` (AquaCo), `callback_delay_seconds` and `callback_result` (TopUpNet). `null` sets `normal_delay_seconds` back to random 2 to 4 seconds, and sets the TopUpNet settings back to `3` and `success`. `POST /_control/reset` restores all of them to their startup values.
- An invalid control body (not JSON, unknown field, wrong type, a number sent as a string) returns `400 {"error_code":"INVALID_REQUEST"}`. A mode the mock does not support also returns `400`. ElectroCo and AquaCo support `normal`, `delay`, `drop_response`, `drop_request`, `refuse` and `down`; TopUpNet supports the same plus `duplicate_callback`; the SMS mock supports `normal`, `delay` and `down`.
- `POST /_control/reset` never resets the id counters: after a reset the next id continues (for example `EC-TX-000004`), so a mock never reuses a `biller_transaction_id` that PayLink may already have stored. Restarting a container does restart the counters, so use `docker compose down -v` to wipe the PayLink database at the same time.
- In `drop_response` and `drop_request` the mock answers an empty `504` after `hang_seconds`. The request log shows `response_status: null` for these requests.
- A second `POST /_control/settlement/tamper` for the same `date` replaces the first one. Unknown fields in a tamper body return `400`.
- Order of checks when a biller payment is created: `down` (503), then request validation (400), then the unknown meter or subscriber check (TopUpNet: the phone check), then idempotency (a known reference gets its first answer again in every mode except `down`, with no new id and no new callback), then the behavior mode. The SMS mock has no idempotency (section 12.5).
- For ElectroCo v2 business requests, check order is `down` (503), signature (401 `INVALID_SIGNATURE`), timestamp (401 `TIMESTAMP_EXPIRED`), body validation (400), unknown meter (404), idempotency, then behavior mode. Signature validation precedes timestamp validation.

### 12.2 ElectroCo

- A well-formed amount that differs from the bill, including `"0.00"`, is `REFUSED` with `AMOUNT_MISMATCH`, not `400`.
- The status query of a refused payment answers `{"status": "REFUSED", "reference": "...", "error_code": "..."}`.
- For v2, an expired timestamp with a wrong signature returns `401 {"error":"INVALID_SIGNATURE"}`. Exactly 300 seconds in either direction is accepted; a greater difference returns `401 {"error":"TIMESTAMP_EXPIRED"}`.
- Missing or malformed `X-Timestamp` or `X-Signature`, uppercase signature hex, non-hex signature, or a signature not exactly 64 lowercase hex characters returns `401 {"error":"INVALID_SIGNATURE"}`. The signature is checked with a constant-time comparison over `f"{timestamp}.".encode() + raw_body_bytes`; the path is not signed. A GET request uses an empty body.
- `amount_piasters` must be a non-negative JSON integer; booleans, floats (including `35000.0`), strings, negative values, missing values and `null` return `400 {"error":"INVALID_REQUEST"}`. Zero is well-formed and is recorded as `REFUSED` with `AMOUNT_MISMATCH`.
- v1 and v2 share recorded payments and idempotency: the same reference sent through either version returns the same recorded payment and transaction id, using that version's response fields.
- The request log stores valid JSON bodies as parsed JSON and invalid JSON bodies as text for both v1 and v2. It logs rejected v2 business requests too, including `401`, `400` and `404` responses; it extracts `merchant_ref` from v2 payment bodies and status paths.
- `create_app` accepts `v2_secret` and `check_timestamp` keyword arguments, which override `ELECTROCO_V2_SECRET` and `ELECTROCO_V2_CHECK_TIMESTAMP`. Defaults are `change_me_dev_only` and `true`; setting timestamp checking to false disables only the timestamp check, not signature verification.

### 12.3 AquaCo

- Every business result, including `4001` (unknown subscriber), is HTTP 200 with the code in `ResultCode`.
- Malformed XML, an XML document with a DTD (`<!DOCTYPE`), an unknown operation or a missing or invalid field returns HTTP 400 with an empty body. The `Content-Type` header is not checked.
- The normal delay applies to every answered GetBill, PayBill and GetPaymentStatus, also in `refuse` mode, for an unknown subscriber and for idempotent repeats. In `delay` mode a new PayBill waits `delay_seconds` instead of the normal delay; GetBill and GetPaymentStatus wait `delay_seconds` only when `applies_to` is `all`.
- A payment equal to or below the bill is accepted, including `0.00`; PayLink checks its own minimum.
- `GetPaymentStatus` returns `AquaTransactionId` when `Status` is `PAID` (section 5.3).

### 12.4 TopUpNet

- `callback_result: "none"` sends no callback, but the top-up still becomes `SUCCESS` after `callback_delay_seconds`, in the status query and in the settlement file.
- `duplicate_callback` sends the two identical callbacks one right after the other.
- The callback `timestamp` is the moment the callback is due: creation time plus `callback_delay_seconds`.
- A callback that is already scheduled is always sent, even after a later behavior change or reset.
- The `INVALID_REQUEST` checks run before the phone check, so a request with both problems gets `INVALID_REQUEST`. The phone number must use ASCII digits. `callback_url` must start with `http://` or `https://`.

### 12.5 SMS provider

- No idempotency: every accepted send creates a new message with a new `message_id`, even with the same `reference`.
- `reference` is optional (absent or `null`). `to` and `message` must be non-empty strings, otherwise `400 {"error_code": "INVALID_REQUEST"}`.
- In `delay` mode the message is accepted (and listed by `GET /sms/messages`) before the wait.
- `POST /_control/reset` also clears the accepted messages. `GET /sms/messages` is never delayed and is not written to the request log.

### 12.6 Team decisions closed on 2026-12-17

- TopUpNet callback endpoint: `POST /callbacks/topupnet` (Biller Integration owns the route; Payment ignores and logs duplicate callbacks).
- Hard case 5 expects **4** SMS requests in `/_control/requests`: the first attempt plus 3 retries (fixed in `tests/hard_cases/test_hc5_sms_down.py`).

### 12.7 Team decisions closed on 2026-12-18

- Refusal rules stay different (§11): ElectroCo refuses any amount different from the bill; AquaCo refuses only an amount above the bill.
- Single-payment limits (5 and 10,000) and the daily limit apply to the bill amount, not the total with the fee.
- The daily limit uses a UTC calendar day.
- The "recorded" and "not recorded" Unknown paths are covered by `tests/unit/payment/services/test_unknown_paths.py`; the limit decisions are pinned by `tests/unit/payment/services/test_limit_decision.py`.
