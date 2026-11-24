# User Stories FR-15 to FR-28

**US-15 (FR-15): Support Three Billers with Different Formats**

**User Story:**

As a customer, I want to pay electricity, water and mobile top-up bills through ElectroCo, AquaCo and TopUpNet from one wallet, so that I do not need a separate channel for each biller.

**Acceptance Criteria:**

1. Given an active biller (ElectroCo with REST and JSON, AquaCo with SOAP-style XML over HTTP, or TopUpNet with asynchronous REST and JSON), When I pay a valid bill, Then the matching adapter sends the request in that biller's own format and the payment follows the defined payment life cycle.
2. Given AquaCo rejects a payment above the bill amount or returns an error code, When the refusal arrives, Then the payment becomes Failed, the reason is stored in failure_reason, and the held money is released to the wallet (FR-12); the customer notification is covered by US-22.
3. Given a new biller must be added, When the team adds it, Then only a new adapter and configuration are added and the existing modules stay unchanged.
4. Given TopUpNet sends the same successful callback twice, When the system processes both callbacks, Then the payment is completed only once, the second callback is ignored, and the duplicate callback is logged.

**Priority:** Must

---

**US-16 (FR-16): Fee Calculation Rules and Promotion**

**User Story:**

As a customer, I want the correct service fee calculated and shown before I pay, so that I know the exact total.

**Acceptance Criteria:**

1. Given an electricity or water bill of 350.00 EGP, When the fee is calculated, Then the fee is 2.50 EGP and the total is 352.50 EGP.
2. Given a mobile top-up or an internet bill, When the fee is calculated, Then the top-up fee is 1.5% of the amount with a minimum of 1 EGP, and the internet fee is 2 EGP up to 200 EGP and 4 EGP above it.
3. Given a promotion period (start and end dates) configured for one biller, When I pay that biller inside the period, Then the fee is 0.00 EGP; outside the period or for another biller, the normal fee applies.
4. Given any fee calculation, When the result is computed, Then it uses exact Decimal values rounded to 2 places, never floating point.

**Priority:** Must

---

**US-17 (FR-17): Agent Payment and Commission**

**User Story:**

As an agent, I want to pay a bill on behalf of a customer and earn a commission, so that I am rewarded for serving customers at my terminal.

**Acceptance Criteria:**

1. Given I am logged in as an agent, When I submit a payment for a customer, Then the payment is stored with both customer_id and agent_id.
2. Given an agent payment with a 2.50 EGP fee, When the payment reaches Completed, Then a commission of 1.00 EGP (40% of the fee) is credited to my wallet as a COMMISSION ledger entry.
3. Given an agent payment that ends as Failed or Rejected, When the final state is set, Then no commission is credited.

**Priority:** Should

---

**US-18 (FR-18): Reject Payments Above Limits**

**User Story:**

As a customer, I want to be told clearly when a payment breaks a limit, so that I understand why it was not accepted.

**Acceptance Criteria:**

1. Given any account, When I pay less than 5 EGP or more than 10,000 EGP, Then the payment is Rejected with a clear reason (below minimum or above maximum single payment).
2. Given a basic account (5,000 EGP daily limit) or a verified account (30,000 EGP daily limit), When the payment would exceed my daily total, Then the payment is Rejected with the reason "daily limit exceeded".
3. Given a Rejected payment, When I check my wallet, Then no money was held and my balance is unchanged.

**Priority:** Must

---

**US-19 (FR-19): Velocity Rule**

**User Story:**

As a compliance owner, I want an account blocked when it sends too many payments in one minute, so that automated fraud and app bugs are limited.

**Acceptance Criteria:**

1. Given an account submits 5 payments within 60 seconds, When the 5th payment is submitted, Then the velocity rule does not reject the 5th payment or block the account, because the rule applies only to more than 5 payments.
2. Given an account made 5 payments in the last 60 seconds, When it submits a 6th payment, Then the payment is Rejected and the account is blocked for 10 minutes.
3. Given the account is blocked, When it submits a payment before blocked_until, Then the payment is Rejected with the reason "account temporarily blocked"; after 10 minutes, new payments are accepted again.

**Priority:** Should

---

**US-20 (FR-20): Support Searches a Payment by Reference**

**User Story:**

As a support employee, I want to find a payment by its reference and see its full history, so that I can answer customer complaints.

**Acceptance Criteria:**

1. Given a valid payment reference, When I search it, Then I see the payment details, its current state, and every status change (from state, to state, event, time) with its ledger entries.
2. Given a reference that does not exist, When I search it, Then I get a "payment not found" message and no data.
3. Given I am not a support employee, When I call the search function, Then access is denied.

**Priority:** Must

---

**US-21 (FR-21): Block and Unblock an Account**

**User Story:**

As a support employee, I want to block and unblock an account, so that I can stop suspicious activity quickly.

**Acceptance Criteria:**

1. Given an active account, When I block it with a reason, Then the account is marked blocked, an audit log entry records who, when and why, and any new payment from it is Rejected.
2. Given a blocked account, When I unblock it, Then new payments from it are accepted again.
3. Given a payment already in progress before the block, When the account is blocked, Then that payment continues its life cycle normally.

**Priority:** Should

---

**US-22 (FR-22): SMS and Push Notifications**

**User Story:**

As a customer, I want an SMS and a push message when my payment completes or fails, so that I always know the result.

**Acceptance Criteria:**

1. Given a payment reaches Completed, When the state changes, Then I receive an SMS and a push message containing the reference and the total.
2. Given a payment becomes Failed (for example AquaCo refused it), When the state changes, Then I receive an SMS that states the reason in clear words.
3. Given the SMS provider is down, When a payment completes, Then the payment is still Completed and only the notification is affected.

**Priority:** Must

---

**US-23 (FR-23): Notification Retry**

**User Story:**

As a support employee, I want failed messages retried automatically and then flagged, so that temporary provider problems do not lose messages silently.

**Acceptance Criteria:**

1. Given an SMS or email fails to send, When the retry runs, Then it is retried up to 3 times and the attempts counter increases each time; a successful retry marks it SENT.
2. Given an SMS still fails after the 3 retries, When the last retry fails, Then the notification is marked UNDELIVERED and the payment state is not changed.

**Priority:** Should

---

**US-24 (FR-24): Edit Fees and Limits Without Redeploying**

**User Story:**

As an admin, I want to change fee and limit values through the system, so that business changes do not need a new release.

**Acceptance Criteria:**

1. Given I am an admin, When I change a fee or limit value (for example the daily payment limit for basic accounts), Then the next payment uses the new value without redeploying.
2. Given I enter an invalid value (negative, non-numeric, or minimum greater than maximum), When I save, Then the change is refused with a clear message and nothing is stored.
3. Given a successful change, When it is saved, Then an audit log entry records the old value, the new value, my id and the time.

**Priority:** Should

---

**US-25 (FR-25): Audit Log**

**User Story:**

As an auditor, I want every money movement and admin action logged with who, when and why, so that any balance can be explained to a regulator.

**Acceptance Criteria:**

1. Given any ledger entry is created (top-up, hold, release, charge, fee income, commission or refund), When it is saved, Then an audit log entry exists that records who, when and why.
2. Given an admin adds, edits or disables a biller or changes a fee or limit, When the action completes, Then it is written to the audit log.
3. Given an audit log entry exists, When anyone tries to edit or delete it, Then the operation is not allowed.

**Priority:** Must

---

**US-26 (FR-26): Daily Reconciliation Report**

**User Story:**

As a support employee, I want a nightly report comparing PayLink records with the biller's settlement file, so that differences are found and reviewed.

**Acceptance Criteria:**

1. Given a settlement file for a date, When reconciliation runs, Then a report is created with the number of matched payments and the number of differences.
2. Given the settlement file lists a payment that PayLink has as Failed, When reconciliation runs, Then the difference is recorded in the report for support to review only, and the payment state is not changed automatically.
3. Given PayLink has a Completed payment that is missing from the file, or the amount in the file differs, When reconciliation runs, Then the difference is recorded in the report for support to review and the payment state is not changed.
4. Given a payment in Unknown, When the file confirms it, Then it becomes Completed; When no matching line is found after the retries, Then it becomes Failed.

**Priority:** Should

---

**US-27 (FR-27): Refund of a Completed Payment**

**User Story:**

As a customer, I want to request a refund of a completed payment, so that I can recover money paid by mistake.

**Acceptance Criteria:**

1. Given a payment in Completed, When I request a refund with a reason, Then a request is created and waits for support approval.
2. Given a pending request, When support approves it, Then a REFUND ledger entry credits my wallet and an audit log entry records the approver; When support rejects it, Then my balance is unchanged.
3. Given a payment that is not Completed or was already refunded, When I request a refund, Then the request is refused with a clear reason.

**Priority:** Could

---

**US-28 (FR-28): Admin Daily Totals**

**User Story:**

As an admin, I want to see daily totals, so that I can follow business performance and biller problems.

**Acceptance Criteria:**

1. Given a chosen date, When I open the daily totals, Then I see the number and sum of payments, the fees earned, the commissions paid and the failures per biller.
2. Given a day with no payments, When I open the report, Then all values are shown as 0.00 and not as an error.

**Priority:** Could

---

## Ambiguities and Decisions (US-15 to US-28)

- **A1:** In FR-17, whose wallet is charged when an agent pays? **Decision:** The customer's wallet is charged; the agent only earns the commission.
- **A2:** In FR-18, does the daily limit count the amount or the total with fee? **Decision:** It counts the bill amount; Rejected and Failed payments do not count.
- **A3:** In FR-19, does a Rejected payment count toward the velocity limit? **Decision:** Yes, every submitted attempt counts.
- **A4:** In FR-27, is the service fee refunded and is the agent commission reversed? **Decision:** The full total is refunded and the commission is reversed.
- **A5:** In FR-24, which payments see the new fee values? **Decision:** Only payments whose bill inquiry happens after the change.
- **A6:** In FR-26, are Unknown payments resolved by the settlement file? **Decision:** Yes (brief section 2.5); all other differences are only flagged.
- **A7:** In FR-27, is a separate table for refund requests needed? Neither the brief nor the class diagram lists one. **Decision:** Open: the team must decide before the database design is fixed (add a table for refund requests or reuse existing tables).

------------------------------------------------------------------------------------------------------------

# Non-Functional Requirements

## NFR-1: Correctness

**Priority:** Must

**Requirement:** The system never charges a customer twice for the same payment and never lets a wallet balance go below zero, even with duplicate requests, duplicate callbacks or simultaneous requests.

**Target:** 0 double charges and 0 negative balances in the duplicate and concurrency tests.

**Tool:** the unit-testing framework (the tests send the duplicate and simultaneous requests), run by GitHub Actions.

**How it is measured:**
- Automated test for hard case 1: the same payment is sent twice with the same idempotency key; the test counts the payments and the CHARGE ledger entries.
- Automated test for hard case 4: two simultaneous payments on a wallet that covers only one; the test checks the final balance.
- Automated test for hard case 6: TopUpNet sends the same successful callback twice; the test checks that the payment is completed only once and the second callback is ignored and logged.
- Load test of 100 parallel requests on one wallet, then a check that the balance computed from the ledger is not negative.

---

## NFR-2: Performance

**Priority:** Should

**Requirement:** The system handles the payment load of a busy day without losing or duplicating payments.

**Target:** 100 payments per second sustained for 1 minute against the mock billers.

**Tool:** a load-test tool (to be chosen by the team), run against the docker compose stack with the mock billers.

**How it is measured:**
- A load-test tool runs against the docker compose stack with the mock billers.
- The report shows the payments per second and the number of failed requests.
- Measured in Phase 2, when the working system exists.

---

## NFR-3: Resilience

**Priority:** Must

**Requirement:** A biller outage does not stop payments to other billers, and a payment still completes if the SMS provider is down.

**Target:** 100% of payments to healthy billers succeed while one biller is down; a biller that does not answer within 10 seconds leads to the Unknown state with the money still held.

**Tool:** the unit-testing framework, with the mock billers (which can be told to fail on purpose) started by docker compose.

**How it is measured:**
- Automated test for hard case 2: ElectroCo answers after 12 seconds; the test checks that the payment is Unknown and the money is held.
- Test with one mock biller switched off: payments are sent to the other two billers and the success rate is counted.
- Automated test for hard case 5: the SMS provider is down and the payment still completes.

---

## NFR-4: Modifiability

**Priority:** Must

**Requirement:** Adding a new biller, or changing a biller's API, changes only the Biller Integration module and configuration.

**Target:** 0 changed files outside the Biller Integration module and configuration.

**Tool:** Git and the GitHub pull request (list of changed files), plus the unit-testing framework for the hard case 8 test.

**How it is measured:**
- For the new-biller test and the ElectroCo v2 change, list the files changed in the pull request and count those outside the Biller Integration module and configuration.
- Automated test for hard case 8: a new mock biller is added through a new adapter and configuration, and all existing tests pass without modification.

---

## NFR-5: Auditability

**Priority:** Must

**Requirement:** Every money movement and every admin action is recorded with who, when and why.

**Target:** 100% of money movements have an audit record with who, when and why.

**Tool:** the unit-testing framework, with a database query that counts ledger entries and audit records.

**How it is measured:**
- Automated test that runs a successful payment, a failed payment with hold release, a top-up and an admin fee change, then compares the number of ledger entries with the number of related audit records; the two numbers must be equal.
- A check that no audit record is missing the who, the when or the why.

---

## NFR-6: Testability

**Priority:** Must

**Requirement:** The domain logic is covered by automated tests, and the pipeline measures the coverage on every push.

**Target:** At least 70% line coverage on domain logic, measured in CI, and 8 separate automated tests, one for each hard case in the brief (section 2.7), each proving the outcome the brief requires. Domain logic means the rule code of the modules (payment state, fees, fraud rules, wallet and ledger rules, reconciliation), not controllers or configuration files.

**Tool:** the coverage tool of the unit-testing framework, reported by GitHub Actions.

**How it is measured:**
- The coverage tool of the unit-testing framework runs in the GitHub Actions workflow; the build fails below 70%.
- The coverage percentage appears in the pipeline report.
- Each hard case has its own named test, and the pipeline test report lists all 8 as passed; a missing or failing hard-case test is a failed check, so a written promise of a test is not enough.

---

## NFR-7: Configurability

**Priority:** Must

**Requirement:** Business rules (limits, fees, commission rate, velocity rule, timeouts, retry delays) are kept in configuration and not in source code.

**Target:** 0 business values hard-coded in source code.

**Tool:** the unit-testing framework, plus the code review of every pull request on GitHub.

**How it is measured:**
- Automated test that changes a configuration value (for example the daily payment limit) and checks that the next payment uses the new value without a restart.
- A code-review checklist item in every pull request, and a search of the source code for the literal business numbers.

---

## NFR-8: Deployability

**Priority:** Must

**Requirement:** A person who only cloned the repository can run the system, and every push is built and tested automatically.

**Target:** At most 2 commands from a clean clone to a running stack (application, database, mock billers), and a green GitHub Actions pipeline on the `phase-1` tag.

**Tool:** Docker and docker compose, and GitHub Actions.

**How it is measured:**
- A teammate clones the repository on a clean machine and follows only the README; the number of commands is counted.
- The pipeline result (build, lint, tests) is checked on the tagged commit.
