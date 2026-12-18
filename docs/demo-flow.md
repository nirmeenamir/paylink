# PayLink 8-minute demo flow

Verified against the isolated Compose project `paylink-load` on 2026-12-18.
The requests below use synthetic customer data. Never copy a live access token
into slides, logs or chat.

## Start the isolated demo stack

The Docker image does not copy `config/`, so the default Compose app exits
without a local config mount. Use this temporary override; it is not committed:

```powershell
Remove-Item Env:RABBITMQ_URL -ErrorAction SilentlyContinue
$override = Join-Path $env:TEMP "paylink-load-override.yml"
@'
services:
  app:
    volumes:
      - ./config:/app/config:ro
  notifications-worker:
    volumes:
      - ./config:/app/config:ro
  reconciliation-worker:
    volumes:
      - ./config:/app/config:ro
'@ | Set-Content -Path $override -Encoding UTF8
$env:COMPOSE_FILE = "docker-compose.yml;$override"
docker compose -p paylink-load up -d --build
Invoke-WebRequest http://localhost:8000/health
docker compose -p paylink-load exec -T app python -m src.biller_catalog.seed
docker compose -p paylink-load exec -T app python -m src.fees.seed
```

Observed health response: `200 {"status":"ok"}`. The catalog and fee seed
commands reported three billers and three fee rules added.

## 0:00–1:00 — Register, authenticate and fund a customer

1. `POST http://localhost:8000/api/auth/register?name=<name>&phone=<phone>&email=<email>&password=<password>`;
   the verified run returned HTTP `200` with a user and bearer token.
2. `POST http://localhost:8000/api/auth/login` with JSON
   `{"phone":"<registered phone>","password":"<password>"}`; the verified run
   returned HTTP `200`. Keep the returned token local.
3. `GET http://localhost:8000/billers/ELECTROCO/services` with
   `Authorization: Bearer <access_token>`; use the returned service `id`.
   The observed seeded service id was
   `95974505-6a60-4434-9463-ec1b81857f78`.
4. `POST http://localhost:8000/api/wallet/topup` with bearer auth and JSON
   `{"amount":"1000.00","description":"Demo wallet funding"}`; verified
   response: HTTP `200`, ledger entry amount `1000.00`.

Say: “A customer is registered, authenticated, and funded through the public
API.”

## 1:00–2:30 — Complete a bill payment

Send `POST http://localhost:8000/api/payments` with bearer auth and:

```json
{
  "idempotency_key": "demo-<new-unique-value>",
  "service_id": "<id returned by the service lookup>",
  "bill_reference": "EC-BILL-0001",
  "fields": {"meter_number": "10000001"},
  "amount": "350.00"
}
```

The documented ElectroCo meter `10000001` is the happy path. Observed result:
HTTP `200`, payment id
`b75a43d2-dfb1-41da-90f3-9ebf3ea056e9`, reference
`PL-20261218-B0FD48615F29`, state `COMPLETED`, biller transaction
`EC-TX-000001`, total `352.50`. `GET /api/wallet/me` returned available
balance `647.50` and held balance `0.00`. The notifications table contained
three `SENT` rows (EMAIL, PUSH, SMS) for that payment.

Say: “The biller confirmed the payment, the wallet charged the bill plus fee,
and the post-commit event reached all notification channels.”

## 2:30–4:00 — Refusal and refund

Reset ElectroCo with
`POST http://localhost:9001/_control/reset`, then use a new customer, top up
`1000.00`, and pay `200.00` with
`{"meter_number":"10000003"}`. The mock contract documents this meter as
`METER_SUSPENDED`.

Observed result: HTTP `200`, payment id
`e1c7ee08-66a4-4126-9482-42f10dec7585`, reference
`PL-20261218-4D06162443BC`, state `REFUNDED`, failure reason
`BILLER_REFUSED: METER_SUSPENDED`. Wallet available balance was `1000.00`
before and after; held balance was `0.00`. The notifications table contained
three `SENT` rows for the `PaymentFailed` event
`009cea8d-f2ba-442f-ab66-9f6155f62032`.

Say: “The biller refused the payment, PayLink released the hold, and the
customer balance was restored without changing it twice.”

## 4:00–6:30 — Resolve an UNKNOWN payment

For a biller-confirmed late result, first `POST
http://localhost:9001/_control/behavior` with:

```json
{"mode":"drop_response","recorded_result":"paid","hang_seconds":30}
```

Send the same payment request shape for meter `10000002`, amount `80.00`.
Observed initial state was `UNKNOWN` after the API's 10-second biller timeout.
Then run:

```powershell
docker compose -p paylink-load exec -T reconciliation-worker `
  python -m src.workers.reconciliation --run-now --day 2026-12-18
```

The worker command exited `0`. Payment
`f23ba3e3-cdc0-4238-bc13-1bbcafd73934` resolved to `COMPLETED`, reference
`PL-20261218-00F414F32728`, biller transaction `EC-TX-000676`. Available
balance was `917.50`, held balance `0.00`. Notifications showed three
`payment_unknown` rows and three `payment_completed` rows, all `SENT`.

For an outcome absent from the biller's settlement, `POST
http://localhost:9001/_control/behavior` with:

```json
{"mode":"drop_request","hang_seconds":30}
```

Make the same meter/amount request with a new customer, then run the
reconciliation command above again. Observed payment
`4f05661e-20db-4a78-9397-5d76889cfd68` resolved from `UNKNOWN` to `REFUNDED`;
available balance returned to `1000.00`, held balance was `0.00`. Notifications
showed three `payment_unknown` and three `payment_failed` rows, all `SENT`.
Both `notifications.payment_events` and `reconciliation.requests` reported
zero queued messages after processing.

Say: “Reconciliation asks Payment to settle the held funds and publish the
resolved outcome; the notification worker processes both events.”

To show notification rows for any of the payment IDs above:

```powershell
docker compose -p paylink-load exec -T db psql -U paylink -d paylink -c "SELECT template, channel, status, count(*) FROM notifications WHERE payment_id = '<payment-id>' GROUP BY template, channel, status ORDER BY template, channel;"
```

For the completed bill, the observed result is three `payment_completed` rows,
one each for EMAIL, PUSH and SMS, all `SENT`. For an UNKNOWN resolved as
completed, there are three `payment_unknown` and three `payment_completed`
rows. A redelivery did not create duplicates because `(event_id, channel)` is
unique.

**NOT WORKING:** the TopUpNet callback adapter calls Payment processing
without its required `publisher` argument. Callback outcomes fail before
publishing; the ElectroCo API demo above does not use this path.

## 6:30–8:00 — Deployment/pipeline note

**NOT WORKING:** `docs/deployment.md` is absent on this branch, so there is no
verified deployment walkthrough to link or claim. The closest existing
reference is [deployment-comparison.md](deployment-comparison.md); it compares
deployment options but is not a runnable pipeline guide. Do not claim a
deployment occurred during this local demo.

Say: “The local payment path is verified; deployment remains a separate
pipeline task and is not demonstrated here.”

## Cleanup

Only remove the isolated project:

```powershell
Remove-Item Env:RABBITMQ_URL -ErrorAction SilentlyContinue
docker compose -p paylink-load down -v --remove-orphans
Remove-Item Env:COMPOSE_FILE -ErrorAction SilentlyContinue
Remove-Item $override
```
