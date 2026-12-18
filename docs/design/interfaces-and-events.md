# Interfaces and events (contract between modules)
 
**Status:** Agreed by Sama (architecture). Module-owner confirmations are tracked in §6.  
**Related:** ADR-001, ADR-002, ADR-003
 
This page fixes the points where modules meet, so everyone can build and test without waiting for the others. Names that already exist in the repository (`tests/fakes`, `src/shared`) are reused on purpose.
 
## 1. Payment events (Payment Processing publishes, Notifications consumes)
 
Events are published only after the payment change is saved (ADR-002). The event carries everything Notifications needs, so Notifications never reads the `payments` or `users` tables (ADR-003).
 
### Common fields (every event)
 
| Field | Meaning |
|---|---|
| `event_id` | Unique id of this event. Consumers use it to ignore duplicates |
| `event_type` | `PaymentCompleted`, `PaymentFailed` or `PaymentUnknown` |
| `occurred_at` | Time of the change, in UTC |
| `version` | Schema version, starts at 1 |
 
### Payment fields (every event)
 
| Field | Meaning |
|---|---|
| `payment_id` | Payment id |
| `reference` | Payment reference shown to the customer (for example `PL-20261210-000123`) |
| `customer_id` | Customer id |
| `customer_phone`, `customer_email` | Where to send messages |
| `biller_code` | For example `ELECTROCO`, `AQUACO`, `TOPUPNET` |
| `amount`, `fee_amount`, `total` | Money as two-decimal strings, for example `"352.50"` |
 
### Extra field per event
 
| Event | When it is published | Extra field |
|---|---|---|
| `PaymentCompleted` | Payment becomes Completed | none |
| `PaymentFailed` | Payment becomes Failed (money is released, then Refunded) | `failure_reason` (clear text for the customer) |
| `PaymentUnknown` | Payment becomes Unknown | none (customer is told it is being processed) |
 
### Messaging rules
 
| Item | Choice |
|---|---|
| Exchange | `paylink.events` (durable topic) |
| Routing keys | `payment.completed`, `payment.failed`, `payment.unknown` |
| Notifications queue | `notifications.payment_events`, bound to `payment.*` |
| Failed deliveries | Dead-letter exchange `paylink.events.dlx` (fanout), queue `paylink.dead_letter` |
| Duplicates | Possible. Consumers must ignore an `event_id` they already handled |
 
Decision to confirm: a **Rejected** payment (fraud check or not enough funds) is answered immediately in the API response and does not create an event or an SMS. The brief asks for SMS and push on completion and on failure only.
 
## 2. Biller port (owned by Payment Processing, implemented by Biller Integration)
 
The port is `BillerAdapter` in `src/payment/ports/biller.py` (ADR-001). Adapters live in `src/biller_integration`. Payment never imports a concrete adapter.
 
| Operation | Input | Result |
|---|---|---|
| `inquire_bill` | required fields (meter number, subscriber code) | `BillInquiryResult` with the bill amount. Not used for TopUpNet: the customer chooses the amount |
| `send_payment` | `BillerPaymentRequest` (unique reference, fields, bill amount) | `BillerResult` |
| `query_payment` | the payment reference | `BillerResult` (used by the Unknown retries after 1, 5 and 15 minutes) |
| `parse_callback` | callback data from the biller | `BillerCallback` (TopUpNet only; other adapters say it is not supported) |
 
`BillerResult` has one outcome (`BillerOutcome`):
 
| Outcome | Meaning | Payment state change |
|---|---|---|
| `CONFIRMED` | Biller paid it | SentToBiller to Completed |
| `REFUSED` (with error code) | Biller refused it | SentToBiller to Failed |
| `PENDING` | Biller accepted and will call back later (TopUpNet) | stays SentToBiller |
| `TIMEOUT` | No answer within the timeout, or the biller is down (503), or the answer cannot be understood | SentToBiller to Unknown, or stays Unknown |
| `NOT_FOUND` | A status check says the biller never received this payment | Unknown to Failed (the biller did not get it, so the hold can be released) |
 
Rules:
 
- The timeout (10 seconds for live billers, from configuration) is handled inside the adapter. The adapter returns `TIMEOUT`; Payment does not measure time.
- Network errors and HTTP 5xx from a biller never reach Payment as exceptions. They become `TIMEOUT`.
- A clear refusal (HTTP 400 or 404 with an error code) becomes `REFUSED` with that code.
- Refusal codes are returned as readable names so every biller looks the same: AquaCo `4002` becomes `AMOUNT_EXCEEDS_BILL`, `4003` `BILL_ALREADY_PAID`, `4004` `PAYMENT_REJECTED`, `4001` `SUBSCRIBER_NOT_FOUND`.
- Input field names in the catalog: `meter_number` for ElectroCo, `subscriber_code` for AquaCo, `phone_number` for TopUpNet.
- Each adapter converts its own formats. Examples: AquaCo XML and error codes, ElectroCo v2 piasters and signature. Payment only sees `Money` and `BillerResult`.
- The adapter for a biller is chosen by a factory from configuration. A new biller means a new adapter and configuration only (hard case 8).
 
## 3. TopUpNet callback

Endpoint: `POST /callbacks/topupnet` (the path in `TOPUPNET_CALLBACK_URL`), implemented in `src/biller_integration/routes.py` and mounted in `src/main.py`. It has no authentication in this phase (team decision).

| Step | Who |
|---|---|
| Callback arrives at `POST /callbacks/topupnet` in Biller Integration | Biller Integration |
| The TopUpNet adapter turns the body into a `BillerCallback`, then a `BillerResult`, and passes it to Payment's public service (`apply_biller_result`) | Biller Integration |
| Payment applies it only if the payment is still waiting. A repeated callback is ignored and logged; the endpoint still answers `200` (hard case 6) | Payment |
 
## 4. Interfaces Payment uses (already stubbed in `tests/fakes`)
 
| Interface | Operations |
|---|---|
| Wallet service | top up, hold, charge, release, credit commission |
| Fraud chain | check a payment, returns passed or not with a reason |
| Audit log | record an action: action, entity type, entity id, actor id, reason. Saved in the caller's transaction |
| Event publisher | publish an event (in memory for tests, outbox and RabbitMQ in the running system) |
 
## 5. Interfaces other modules need from Payment
 
| Needed by | Operation |
|---|---|
| Reconciliation | list the payments of a day; find a payment by biller transaction id or by reference |
| Reconciliation | confirm or fail an Unknown payment (Payment applies the state rules) |
| Fraud checks | total paid today by an account; number of payments in the last 60 seconds |
| Support search | find a payment by reference with its history |
 
## 6. To confirm before coding
 
1. Abdallah: the four event fields `customer_phone` and `customer_email` can be filled from the payment flow without extra queries.
2. Abdallah: the Payment operations in section 5 exist.
3. Nirmeen: the queue and routing names in section 1, and that Reconciliation reads through the Payment interface in section 5.
4. Habiba: Fraud uses the two Payment operations in section 5 and the Fees limit service.
5. Everyone: Rejected payments create no event.
6. `docs/design/class.puml` shows the biller port inside the payment package and the adapters inside Biller Integration.
 