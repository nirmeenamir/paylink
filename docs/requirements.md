
## Problem Summary

PayLink is a digital payment company in Egypt that allows customers to pay their utility bills, such as electricity, water, mobile, and internet bills, through a mobile application or authorized agents. It aims to make bill payments easier and faster without the need to visit utility offices.

The main challenge is building a reliable backend that handles customers' money accurately and processes payments correctly. The system must deal with different biller systems, prevent duplicate payments, and handle failures without losing or incorrectly charging customers' money.

The goal of this project is to design and build a reliable, modular, and extensible backend for PayLink. The system should support secure wallet operations, accurate bill payments, and future expansion to new billers while maintaining correct financial records.

## Stakeholders

**1. Customers**

People who use PayLink to pay their utility bills through the mobile application or agents. They need accurate payments, correct charges, and transaction receipts.

**2. Agents**

Small shop owners who use PayLink terminals to make bill payments on behalf of customers and earn commissions on transactions.

**3. Admins**

PayLink employees responsible for managing billers and services, updating fees and transaction limits, and viewing daily transaction totals.

**4. Support Employees**

PayLink staff responsible for searching payments by reference, reviewing payment history, blocking and unblocking accounts, and reviewing reconciliation differences.

**5. Billers**

Utility companies, such as electricity, water, mobile, and internet providers, that issue bills and receive payments through PayLink. They need to receive payments quickly and correctly.

**6. Regulatory Authorities**

Authorities that may oversee PayLink's financial activities and become involved if customers are incorrectly charged or financial issues occur.


# User Stories FR-1 to FR-28


**US-1 (FR-1): Register Customer**

**User Story:**

As a new customer, I want to register a PayLink account, so that I can use PayLink services.

**Acceptance Criteria:**

1. Given I am a new customer, When I submit valid registration details, Then my customer account and an associated wallet are created with a basic verification level.

**Priority:** Must

---

**US-2 (FR-2): Upgrade to Verified**

**User Story:**

As an admin, I want to upgrade a basic-level customer to verified, so that the customer can perform transactions with higher limits.

**Acceptance Criteria:**

1. Given I have a basic verification level, When my account is successfully upgraded, Then my verification level changes to verified and my daily payment limit increases to 30,000 EGP.

**Priority:** Should

---

**US-3 (FR-3): View Wallet and History**

**User Story:**

As a customer, I want to view my wallet balance and transaction history, so that I can track my money and previous transactions.

**Acceptance Criteria:**

1. Given I have a wallet, When I view my wallet, Then the system displays my available balance, held balance, and transaction history.

**Priority:** Must

---

**US-4 (FR-4): Top Up Wallet**

**User Story:**

As a customer, I want to top up my wallet using a simulated card or agent cash, so that I have money to pay bills.

**Acceptance Criteria:**

1. Given I have a wallet, When I successfully top up using a simulated card or agent cash, Then my available wallet balance increases by the top-up amount, a corresponding ledger entry is created, and the transaction appears in my transaction history.

**Priority:** Must

---

**US-5 (FR-5): Ledger-Based Balance Management**

**User Story:**

As the system, I want to record every wallet balance change in the ledger, so that wallet balances remain accurate and traceable.

**Acceptance Criteria:**

1. Given a wallet balance changes, When the change is successfully processed, Then a corresponding ledger entry is created.
2. Given a wallet balance is requested, When the system calculates it, Then the balance is calculated from ledger entries rather than being directly overwritten.

**Priority:** Must

---

**US-6 (FR-6): Manage Billers and Services**

**User Story:**

As an admin, I want to add, edit, and disable billers and services, so that I can control which services are available to customers.

**Acceptance Criteria:**

1. Given I am an admin, When I add or edit a biller or service with valid details, Then the change is saved.
2. Given a biller or service is active, When an admin disables it, Then it is marked as disabled and is no longer available for new customer payments.

**Priority:** Must

---

**US-7 (FR-7): View Billers and Required Fields**

**User Story:**

As a customer, I want to see the list of billers and the input fields each one requires, so that I know what to enter before paying.

**Acceptance Criteria:**

1. Given I open the biller list, When the list is displayed, Then I see the active billers and their services.
2. Given I select a service, When its details open, Then I see the required fields (for example, meter number or phone number).

**Priority:** Must

---

**US-8 (FR-8): Bill Inquiry**

**User Story:**

As a customer, I want to run a bill inquiry and see the amount, fee, and total, so that I know exactly what I will pay before confirming the payment.

**Acceptance Criteria:**

1. Given I enter valid required fields for a service, When I run a bill inquiry, Then I see the bill amount, the service fee, and the total amount to be paid.
2. Given the bill amount and service fee are displayed, When the inquiry result is calculated, Then the total amount equals the bill amount plus the service fee.

**Priority:** Must

---

**US-9 (FR-9): Pay a Bill**

**User Story:**

As a customer, I want to pay a bill using my wallet, so that I can pay my bills without visiting the biller's office.

**Acceptance Criteria:**

1. Given I have sufficient available funds, When I confirm the bill payment, Then the payment request is submitted to the biller using my wallet.
2. Given I do not have sufficient available funds, When I confirm the bill payment, Then the payment is rejected with a clear reason and its state is Rejected.
3. Given the biller confirms the payment, When the payment completes, Then the held amount becomes a final charge and the payment state is Completed.

**Priority:** Must

---

**US-10 (FR-10): Idempotent Requests**

**User Story:**

As a customer, I want PayLink to recognize repeated payment requests, so that I am not charged twice if I retry a request due to a slow network.

**Acceptance Criteria:**

1. Given a payment request has already been processed with an idempotency key, When the same request is submitted again with the same key, Then the system returns the original result.
2. Given the same payment request is submitted multiple times with the same key, When the requests are processed, Then only one payment is executed and only one charge is made.

**Priority:** Must

---

**US-11 (FR-11): Payment Life Cycle**

**User Story:**

As the system, I want to enforce the defined payment life cycle, so that every payment follows valid state transitions.

**Acceptance Criteria:**

1. Given a payment exists, When its state changes, Then it must be in exactly one state at any time.
2. Given a payment is in a specific state, When an invalid state transition is requested, Then the transition is rejected.
3. Given a payment is in a specific state, When a valid transition defined in the payment life cycle is requested, Then the system accepts the transition.
4. Given a payment is in Completed, Rejected, or Refunded state, When any further state transition is requested, Then the transition is rejected.

**Priority:** Must

---

**US-12 (FR-12): Hold and Release Funds**

**User Story:**

As a customer, I want my money to be held before the biller is called and released if the payment fails, so that I do not lose money on a failed payment.

**Acceptance Criteria:**

1. Given the fraud checks pass and I have sufficient available funds, When a payment is initiated, Then the total amount moves from my available balance to my held balance before the biller is called.
2. Given a payment is confirmed as Failed, When the failure is processed, Then the held amount is released back to my available balance and the payment transitions to Refunded.

**Priority:** Must

---

**US-13 (FR-13): Timeout and Retry**

**User Story:**

As a customer, I want a payment that times out to be handled safely, so that I am neither charged incorrectly nor refunded too early.

**Acceptance Criteria:**

1. Given a live biller does not respond within 10 seconds, When the timeout occurs, Then the payment becomes Unknown, I am informed that it is still being processed, and my money remains held.
2. Given a payment is in the Unknown state, When the retry rules run, Then the system re-queries the biller's payment status up to 3 times, after 1, 5, and 15 minutes.
3. Given a payment is in the Unknown state, When the biller has not confirmed whether the payment succeeded or failed, Then the held amount is not automatically released.

**Priority:** Must

---

**US-14 (FR-14): Asynchronous Callbacks**

**User Story:**

As the system, I want to receive and process asynchronous callbacks from TopUpNet while ignoring duplicates, so that payment statuses are updated correctly without duplicate processing.

**Acceptance Criteria:**

1. Given a payment is awaiting a callback, When TopUpNet sends a valid success or failed callback, Then the system updates the payment according to the defined payment life cycle.
2. Given a callback has already been processed, When TopUpNet sends the same callback again, Then the duplicate is ignored and logged, and the payment is not processed twice.

**Priority:** Must

---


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

## AI-Identified Ambiguities and Proposed Team Interpretations

| Question | Proposed Interpretation (Not Explicitly Stated in the Brief) | Unresolved Ambiguity for TA |
|---|---|---|
| **Q1. Which wallet is debited when an agent pays on behalf of a customer? (FR-17)** | The customer's wallet is assumed to be debited, while the agent receives the commission separately. | The brief does not specify whose wallet funds the payment or whether the agent collects cash from the customer. |
| **Q2. Are partial bill payments allowed? (FR-8, FR-9)** | We propose requiring the full bill amount for bill payments. TopUpNet is treated separately as a mobile top-up based on a specified top-up amount. **Team decision (Sama, 2026-12-18):** the biller mocks keep their own refusal rules — ElectroCo refuses any amount different from the bill (`AMOUNT_MISMATCH`); AquaCo refuses only an amount above the bill (`4002 AMOUNT_EXCEEDS_BILL`) and accepts equal or lower amounts. The adapters map each biller's rule to the standard `BillerResult` (see `docs/mock-contracts.md` §11). | The brief does not explicitly confirm whether ElectroCo, AquaCo, or NetCo accept partial payments, or who determines the TopUpNet amount. |
| **Q3. How should refunds of Completed payments work? (FR-27)** | We propose handling them through a separate refund request and approval process without changing the original Completed state. A full refund and commission reversal could also be considered. | The brief does not define the refund lifecycle for completed payments, whether fees and commissions are reversed, or how refund requests are stored. |
| **Q4. How are asynchronous payments and Unknown payments handled? (FR-14, FR-26)** | A TopUpNet payment remains in `SentToBiller` after acceptance until its callback arrives. Settlement files can help resolve Unknown payments, as described in the payment lifecycle. | The brief does not clarify whether the 10-second timeout and retry rules apply to TopUpNet, or how long to wait for a missing callback. |
| **Q5. How are daily limits and velocity limits calculated? (FR-18, FR-19)** | We propose counting pending payments toward the daily limit and counting every submitted payment attempt, including Rejected attempts, toward the velocity limit. **Team decision (Sama, 2026-12-18):** the single-payment limits (5 and 10,000) and the daily limit apply to the **bill amount** (before the service fee); in-flight payments (`FUNDS_HELD`, `SENT_TO_BILLER`, `UNKNOWN`) count toward the daily limit and every submitted attempt, including `Rejected`, counts toward velocity; the daily limit uses a **UTC calendar day**. | The brief does not clarify whether daily limits use the bill amount or total including fees, whether top-ups follow the same limits, or whether the daily limit uses a calendar day or rolling 24 hours. |
| **Q6. Who performs customer verification upgrades, and when do fee changes apply? (FR-2, FR-24)** | We propose that an Admin performs verification upgrades and that new fees apply to inquiries made after the fee update. | The brief does not specify who performs the upgrade, what verification is required, or explicitly define when updated fees take effect. |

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

Priority: Must

Requirement: An outage affecting one biller does not stop payments to other billers, and an SMS provider outage does not prevent a payment from completing.

Target: In a one-minute automated test, send 30 payment requests to each of two healthy billers while a third biller is unavailable. All requests to the healthy billers complete successfully. Requests to the unavailable biller become Unknown after 10 seconds, and their funds remain held.

Tool: Automated tests using the mock billers and SMS provider in the docker compose stack.

How it is measured:
- Run two healthy mock billers and one unavailable mock biller, then send 30 requests to each healthy biller during one minute.
- Check that requests to the healthy billers complete successfully, while requests to the unavailable biller become Unknown after 10 seconds and the funds remain HELD.
- Disable the SMS provider and check that the payment still completes.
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

Requirement: The system's domain logic is covered by automated tests, and the pipeline reports the coverage percentage.

Target: In Phase 2, line coverage for domain logic is at least 70%, with a separate automated test for each of the eight hard cases in section 2.7 of the brief. In Phase 1, GitHub Actions builds, lints, and runs at least one automated test.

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

---

# FR → Story → Module → Test Traceability

Maps every functional requirement (FR-1 to FR-28) to its user story, owning module(s) and the automated test(s) that cover it in this repository. A dash (`—`) means no automated test exists yet. Every hard-case test is now a real, passing test.

| FR | User story | Module(s) | Test(s) |
|---|---|---|---|
| FR-1 | US-1 Register Customer | Accounts and Wallet (`src/identity/`, `src/wallet/`) | `tests/unit/identity/service_test.py::test_basic_register`, `tests/unit/identity/service_test.py::test_duplicate_registration`, `tests/unit/identity/service_test.py::test_repeated_registration`, `tests/unit/identity/service_test.py::test_register_missing_value`, `tests/unit/identity/service_test.py::test_invalid_email`, `tests/unit/identity/service_test.py::test_token_failure_rolls_back`, `tests/unit/wallet/test_service.py::test_create_for_user_creates_wallet_when_user_has_none` |
| FR-2 | US-2 Upgrade to Verified | Accounts and Wallet (`src/identity/`) | `tests/unit/identity/service_test.py::test_state_change_and_repeat` (the `verify_user` case), `tests/unit/identity/service_test.py::test_verify_user_does_not_record_audit_entry` |
| FR-3 | US-3 View Wallet and History | Accounts and Wallet (`src/wallet/`) | `tests/unit/wallet/test_service.py::test_get_wallet_returns_balances_and_history`, `tests/unit/wallet/test_service.py::test_get_wallet_returns_zero_balances_and_no_entries`, `tests/unit/wallet/test_service.py::test_get_wallet_raises_when_user_has_no_wallet`, `tests/unit/wallet/test_service.py::test_available_balance_sums_only_available_entries`, `tests/unit/wallet/test_service.py::test_held_balance_sums_only_held_entries`, `tests/unit/wallet/test_routes.py::test_top_up_commits_the_transaction`, `tests/integration/test_payment_wallet_routes_mounted.py::test_payment_and_wallet_routes_are_mounted` |
| FR-4 | US-4 Top Up Wallet | Accounts and Wallet (`src/wallet/`) | `tests/unit/wallet/test_service.py::test_top_up_creates_available_ledger_entry`, `tests/unit/wallet/test_service.py::test_top_up_rejects_non_positive_amount`, `tests/unit/wallet/test_service.py::test_top_up_raises_when_user_has_no_wallet`, `tests/unit/wallet/test_service.py::test_top_up_uses_a_default_audit_reason`, `tests/unit/wallet/test_routes.py::test_top_up_commits_the_transaction`, `tests/integration/test_wallet_topup_route_forwarding.py::test_wallet_topup_route_passes_description_by_keyword` |
| FR-5 | US-5 Ledger-Based Balance Management | Accounts and Wallet (`src/wallet/`) | `tests/unit/wallet/test_service.py::test_available_balance_sums_only_available_entries`, `tests/unit/wallet/test_service.py::test_held_balance_sums_only_held_entries`, `tests/unit/wallet/test_service.py::test_top_up_creates_available_ledger_entry`, `tests/unit/wallet/test_service.py::test_hold_creates_paired_entries_without_payment_record`, `tests/unit/wallet/test_service.py::test_release_creates_hold_release_entries`, `tests/unit/wallet/test_service.py::test_charge_creates_charge_and_fee_income_entries`, `tests/unit/wallet/test_service.py::test_credit_commission_creates_commission_entry`, `tests/unit/wallet/test_service.py::test_credit_refund_creates_refund_entry` |
| FR-6 | US-6 Manage Billers and Services | Biller Catalog (`src/biller_catalog/`) | `tests/unit/test_catalog_domain.py::test_biller_accepts_a_valid_code_and_is_active_by_default`, `tests/unit/test_catalog_domain.py::test_service_accepts_amounts_inside_the_range_including_the_edges`, `tests/unit/test_catalog_domain.py::test_service_rejects_amounts_outside_the_range`, `tests/unit/test_catalog_domain.py::test_service_is_payable_when_both_biller_and_service_are_active`, `tests/unit/test_catalog_domain.py::test_disabled_service_is_not_payable`, `tests/unit/test_catalog_domain.py::test_service_of_a_disabled_biller_is_not_payable`, `tests/unit/test_catalog_models.py::test_tables_have_the_names_other_modules_rely_on`, `tests/unit/test_catalog_models.py::test_biller_services_has_the_columns_of_the_er_diagram`, `tests/unit/test_catalog_models.py::test_rows_convert_to_domain_objects`, `tests/unit/test_catalog_service.py::test_admin_creates_a_biller_and_it_is_audited`, `tests/unit/test_catalog_service.py::test_admin_adds_a_service_with_its_fields`, `tests/unit/test_catalog_service.py::test_api_admin_creates_a_biller_and_customer_lists_it`, `tests/unit/test_catalog_service.py::test_api_documents_the_eleven_catalog_endpoints` |
| FR-7 | US-7 View Billers and Required Fields | Biller Catalog (`src/biller_catalog/`) | `tests/unit/test_catalog_domain.py::test_service_has_a_bill_inquiry_by_default`, `tests/unit/test_catalog_domain.py::test_top_up_service_has_no_bill_inquiry`, `tests/unit/test_catalog_domain.py::test_phone_field_accepts_valid_numbers`, `tests/unit/test_catalog_domain.py::test_check_fields_returns_nothing_when_everything_is_fine`, `tests/unit/test_catalog_domain.py::test_check_fields_flags_a_missing_required_field`, `tests/unit/test_catalog_domain.py::test_check_fields_flags_an_invalid_value`, `tests/unit/test_catalog_domain.py::test_check_fields_reports_every_problem_in_field_order`, `tests/unit/test_catalog_service.py::test_get_payable_service_returns_rules_and_fields`, `tests/unit/test_catalog_service.py::test_api_service_with_fields_and_customer_view` |
| FR-8 | US-8 Bill Inquiry | Payment Processing (`src/payment/`), Biller Integration (`src/biller_integration/`), Fees and Commissions (`src/fees/`) | `tests/unit/fees/test_fee_service.py::test_quote_shows_amount_fee_and_total`, `tests/unit/fees/test_fee_service.py::test_fee_comes_from_the_stored_rule`, `tests/unit/payment/services/test_initiation.py::test_inquire_bill_returns_bill_fee_and_total`, `tests/unit/payment/services/test_initiation.py::test_inquire_bill_rejects_unknown_biller`, `tests/unit/test_electroco.py::test_inquire_bill_success_sends_v1_request_and_returns_money`, `tests/unit/test_aquaco.py::test_inquire_bill_success_sends_soap_request_and_returns_money`, `tests/unit/test_topupnet.py::test_inquire_bill_is_not_supported`, `tests/unit/test_catalog_domain.py::test_check_fields_returns_nothing_when_everything_is_fine` |
| FR-9 | US-9 Pay a Bill | Payment Processing (`src/payment/`) | `tests/unit/payment/services/test_initiation.py::test_create_payment_completes_and_charges_the_customer`, `tests/unit/payment/services/test_initiation.py::test_create_payment_timeout_marks_unknown_and_keeps_hold`, `tests/unit/payment/services/test_initiation.py::test_create_payment_rejects_on_fraud_failure`, `tests/unit/payment/services/test_initiation.py::test_create_payment_rejects_insufficient_funds`, `tests/hard_cases/test_hc2_biller_timeout.py::test_hc2_biller_timeout`, `tests/hard_cases/test_hc3_biller_refusal.py::test_hc3_biller_refusal`, `tests/integration/test_payment_notification_event_flow.py::test_payment_outcomes_reach_notifications_once` |
| FR-10 | US-10 Idempotent Requests | Payment Processing (`src/payment/`) | `tests/hard_cases/test_hc1_idempotency.py::test_hc1_idempotency`, `tests/unit/payment/services/test_initiation.py::test_create_payment_idempotent_replay_returns_the_first_payment`, `tests/unit/payment/test_repository.py::test_create_payment_rejects_duplicate_idempotency_key`, `tests/unit/payment/domain/test_idempotency.py` |
| FR-11 | US-11 Payment Life Cycle | Payment Processing (`src/payment/`) | `tests/unit/payment/domain/test_payments.py`, `tests/unit/payment/domain/test_payment_state.py`, `tests/unit/payment/domain/test_enums.py`, `tests/unit/payment/domain/test_history.py`, `tests/unit/payment/test_repository.py::test_add_and_get_status_history_returns_entries_in_order`, `tests/unit/payment/services/test_processing.py::test_apply_confirmed_completes_and_charges_once`, `tests/unit/payment/services/test_processing.py::test_apply_refused_releases_hold_once_and_emits_failed` |
| FR-12 | US-12 Hold and Release Funds | Payment Processing (`src/payment/`), Accounts and Wallet (`src/wallet/`) | `tests/unit/wallet/test_service.py::test_hold_creates_paired_entries_without_payment_record`, `tests/unit/wallet/test_service.py::test_hold_rejects_insufficient_available_balance`, `tests/unit/wallet/test_service.py::test_release_creates_hold_release_entries`, `tests/unit/wallet/test_service.py::test_release_rejects_missing_hold`, `tests/unit/wallet/test_service.py::test_charge_creates_charge_and_fee_income_entries`, `tests/hard_cases/test_hc4_concurrent_payments.py::test_hc4_concurrent_payments`, `tests/nfr/test_nfr1_correctness.py::test_nfr1_100_parallel_payments_never_make_the_balance_negative` |
| FR-13 | US-13 Timeout and Retry | Payment Processing (`src/payment/`), Biller Integration (`src/biller_integration/`) | `tests/unit/test_electroco.py::test_send_payment_no_clear_answer_is_timeout`, `tests/unit/test_electroco.py::test_query_payment_biller_down_stays_unknown`, `tests/unit/test_aquaco.py::test_send_payment_no_clear_answer_is_timeout`, `tests/unit/test_aquaco.py::test_query_payment_no_clear_answer_stays_unknown`, `tests/unit/test_topupnet.py::test_send_payment_no_clear_answer_is_timeout`, `tests/unit/test_topupnet.py::test_query_payment_no_clear_answer_stays_unknown`, `tests/unit/test_nfr7_biller_timeout.py::test_changing_the_biller_timeout_config_changes_the_adapters`, `tests/unit/notifications/test_templates.py::test_unknown_message_says_payment_is_being_processed`, `tests/unit/notifications/test_notification_service.py::test_unknown_and_refunded_events_send_three_notifications`, `tests/hard_cases/test_hc2_biller_timeout.py::test_hc2_biller_timeout`, `tests/unit/payment/services/test_initiation.py::test_create_payment_timeout_marks_unknown_and_keeps_hold`, `tests/unit/payment/services/test_unknown_paths.py`; the Payment `Unknown` transition and late-result resolution are implemented; the scheduled 1/5/15-minute requery loop is not implemented yet (status queries resolve Unknown through late callbacks and reconciliation) |
| FR-14 | US-14 Asynchronous Callbacks | Biller Integration (`src/biller_integration/`), Payment Processing (`src/payment/`) | `tests/unit/test_topupnet.py::test_parse_callback_success`, `tests/unit/test_topupnet.py::test_parse_callback_failed_keeps_the_error_code`, `tests/unit/test_topupnet.py::test_parse_callback_failed_without_a_code`, `tests/unit/test_topupnet.py::test_parse_callback_twice_gives_the_same_result`, `tests/unit/test_topupnet.py::test_parse_callback_invalid_message_is_bad_request`, `tests/hard_cases/test_hc6_duplicate_callback.py::test_hc6_duplicate_callback`, `tests/unit/test_topupnet_callback.py`, `tests/unit/payment/services/test_processing.py::test_duplicate_callback_is_ignored_and_logged`, `tests/unit/payment/services/test_processing.py::test_apply_biller_result_rejects_unknown_reference` |
| FR-15 | US-15 Support Three Billers with Different Formats | Biller Integration (`src/biller_integration/`), Biller Catalog (`src/biller_catalog/`) | `tests/unit/test_electroco.py`, `tests/unit/test_aquaco.py`, `tests/unit/test_topupnet.py`, `tests/unit/test_biller_factory.py::test_default_factory_supports_the_three_live_billers`, `tests/unit/test_biller_factory.py::test_hc8_new_biller_needs_only_an_adapter_and_a_registration`, `tests/unit/test_catalog_domain.py::test_a_new_biller_needs_no_code_change`, `tests/hard_cases/test_hc3_biller_refusal.py::test_hc3_biller_refusal`, `tests/hard_cases/test_hc8_new_biller.py::test_hc8_new_biller`, `tests/hard_cases/test_hc8_new_biller.py::test_hc8_existing_modules_never_import_biller_adapters_or_factory`, `tests/integration/test_electroco_v2_mock.py` |
| FR-16 | US-16 Fee Calculation Rules and Promotion | Fees and Commissions (`src/fees/`) | `tests/unit/fees/test_fee_strategies.py`, `tests/unit/fees/test_fee_rule.py`, `tests/unit/fees/test_fee_rule_config.py`, `tests/unit/fees/test_fee_service.py`, `tests/unit/fees/test_fee_repositories.py`, `tests/unit/fees/test_fee_models.py`, `tests/unit/fees/test_nfr7_configurability.py::test_changing_the_promotion_fee_config_changes_the_fee_in_a_promotion`, `tests/unit/test_money.py::test_quantizes_half_up_to_two_places` |
| FR-17 | US-17 Agent Payment and Commission | Fees and Commissions (`src/fees/`), Payment Processing (`src/payment/`), Accounts and Wallet (`src/wallet/`) | `tests/unit/fees/test_commission.py`, `tests/unit/fees/test_commission_service.py`, `tests/unit/fees/test_commission_model.py`, `tests/unit/fees/test_commission_repository.py`, `tests/unit/test_commissions_migration.py`, `tests/unit/fees/test_fee_service.py::test_commission_is_40_percent_of_the_fee`, `tests/unit/fees/test_fee_service.py::test_no_fee_means_no_commission`, `tests/unit/fees/test_nfr7_configurability.py::test_changing_the_commission_rate_config_changes_the_commission`, `tests/unit/wallet/test_service.py::test_credit_commission_creates_commission_entry`, `tests/unit/payment/services/test_initiation.py::test_create_agent_payment_credits_commission_to_the_agent`, `tests/unit/payment/services/test_processing.py::test_agent_payment_confirmation_credits_commission_once`, `tests/unit/payment/services/test_processing.py::test_zero_fee_agent_payment_records_zero_commission_without_credit`, `tests/unit/payment/services/test_reporting.py::test_daily_totals_completed_payments_commissions_and_sorted_failures` |
| FR-18 | US-18 Reject Payments Above Limits | Fraud Checks (`src/fraud/`), Fees and Commissions (`src/fees/`) | `tests/unit/fraud/test_daily_limit_rule.py`, `tests/unit/fraud/test_fraud_wiring.py::test_the_chain_rejects_a_payment_above_the_daily_limit`, `tests/unit/fraud/test_fraud_chain.py::test_daily_limit_failure_is_reported_by_the_chain`, `tests/unit/fees/test_fee_service.py::test_fraud_follows_a_limit_changed_by_the_admin`, `tests/unit/fees/test_fee_admin_limits.py`, `tests/unit/fees/test_fee_models.py::test_limit_configs_has_the_columns_of_the_er_diagram`, `tests/unit/payment/services/test_limit_decision.py::test_limits_allow_bill_amount_at_the_edges`, `tests/unit/payment/services/test_limit_decision.py::test_limits_reject_bill_amount_outside_the_edges` |
| FR-19 | US-19 Velocity Rule | Fraud Checks (`src/fraud/`) | `tests/unit/fraud/test_velocity_rule.py`, `tests/unit/fraud/test_fraud_chain.py::test_rapid_payments_block_the_account_for_ten_minutes`, `tests/unit/fraud/test_fraud_wiring.py::test_the_velocity_rule_blocks_after_five_payments_in_a_minute`, `tests/unit/fraud/test_identity_account_directory.py::test_rapid_payments_block_the_real_account_for_ten_minutes`, `tests/unit/fraud/test_nfr7_configurability.py::test_changing_the_velocity_config_changes_the_fraud_chain` |
| FR-20 | US-20 Support Searches a Payment by Reference | Payment Processing (`src/payment/`) | `tests/unit/payment/services/test_processing.py::test_search_payment_returns_history_and_ledger_entries_for_support`, `tests/unit/payment/services/test_processing.py::test_search_payment_requires_support`, `tests/unit/payment/services/test_processing.py::test_search_payment_rejects_invalid_token_and_missing_reference`, `tests/unit/payment/test_routes.py::test_search_payment_returns_payment_detail_shape` |
| FR-21 | US-21 Block and Unblock an Account | Accounts and Wallet (`src/identity/`), Fraud Checks (`src/fraud/`) | `tests/unit/identity/service_test.py::test_state_change_and_repeat`, `tests/unit/identity/service_test.py::test_block_then_unblock_login`, `tests/unit/identity/service_test.py::test_block_user_records_audit_entry`, `tests/unit/identity/service_test.py::test_unblock_user_records_audit_entry`, `tests/unit/identity/service_test.py::test_block_user_temporary`, `tests/unit/identity/service_test.py::test_is_blocked`, `tests/unit/identity/router_test.py`, `tests/unit/fraud/test_blocked_account_rule.py`, `tests/unit/fraud/test_identity_account_directory.py`; the in-progress-payment case (US-21 AC3) has no dedicated automated test yet |
| FR-22 | US-22 SMS and Push Notifications | Notifications (`src/notifications/`) | `tests/unit/notifications/test_notification_service.py::test_completed_event_sends_one_notification_per_channel`, `tests/unit/notifications/test_notification_service.py::test_payment_failed_uses_failure_template_and_renders_reason`, `tests/unit/notifications/test_templates.py`, `tests/unit/notifications/test_senders.py`, `tests/unit/notifications/test_notification_model.py`, `tests/hard_cases/test_hc5_sms_down.py::test_hc5_sms_down_payment_completes_and_sms_is_undelivered`, `tests/hard_cases/test_hc5_sms_down.py::test_hc5_other_channels_unaffected_when_sms_down` |
| FR-23 | US-23 Notification Retry | Notifications (`src/notifications/`) | `tests/unit/notifications/test_notification_service.py::test_hc5_sms_delivery_failure_retries_four_times_and_continues`, `tests/unit/notifications/test_notification_service.py::test_sms_failure_twice_then_success_retries_with_expected_delays`, `tests/unit/notifications/test_notification_service.py::test_sms_failure_three_times_then_success_uses_four_attempts`, `tests/unit/notifications/test_notification_service.py::test_zero_max_retries_makes_one_attempt_without_sleeping`, `tests/unit/notifications/test_senders.py::test_sms_sender_raises_delivery_error_for_unsuccessful_responses`, `tests/hard_cases/test_hc5_sms_down.py::test_hc5_sms_down_payment_completes_and_sms_is_undelivered` |
| FR-24 | US-24 Edit Fees and Limits Without Redeploying | Fees and Commissions (`src/fees/`) | `tests/unit/fees/test_fees_routes.py`, `tests/unit/fees/test_fee_admin_limits.py`, `tests/unit/fees/test_fee_admin_rules.py`, `tests/unit/fees/test_fee_repositories.py::test_admin_and_fee_service_work_together_on_the_database`, `tests/unit/fees/test_fee_wiring.py::test_an_admin_change_is_used_by_the_same_service`, `tests/unit/fees/test_fee_service.py::test_an_admin_change_is_used_by_the_next_call`, `tests/unit/fees/test_fee_service.py::test_fraud_follows_a_limit_changed_by_the_admin` |
| FR-25 | US-25 Audit Log | Shared/Audit (`src/shared/`) | `tests/unit/test_audit_log.py`, `tests/unit/identity/service_test.py::test_block_user_records_audit_entry`, `tests/unit/identity/service_test.py::test_unblock_user_records_audit_entry`, `tests/unit/identity/service_test.py::test_verify_user_does_not_record_audit_entry`, `tests/unit/fees/test_fee_admin_limits.py::test_the_change_is_audited`, `tests/unit/fees/test_fee_admin_limits.py::test_if_the_audit_fails_the_change_is_not_saved`, `tests/unit/fees/test_fee_admin_rules.py::test_the_fee_change_is_audited`, `tests/unit/fees/test_fee_admin_rules.py::test_setting_a_promotion_is_audited`, `tests/unit/fees/test_fee_admin_rules.py::test_if_the_audit_fails_the_fee_change_is_not_saved`, `tests/unit/wallet/test_service.py::test_top_up_uses_a_default_audit_reason`, `tests/unit/payment/services/test_initiation.py::test_create_payment_biller_refusal_audits_release_and_failure`, `tests/unit/payment/services/test_refund.py::test_release_failed_payment_audits_failed_release_with_payer`, `tests/integration/test_nfr5_auditability.py::test_every_money_movement_has_complete_audit_record`; the append-only trigger in the migration still has no automated test |
| FR-26 | US-26 Daily Reconciliation Report | Reconciliation (`src/reconciliation/`) | `tests/unit/reconciliation/test_reconciliation_service.py`, `tests/unit/reconciliation/test_settlement_parser.py`, `tests/unit/reconciliation/test_reconciliation_models.py`, `tests/hard_cases/test_hc7_settlement_mismatch.py::test_hc7_settlement_lists_failed_payment_is_flagged_not_changed`, `tests/hard_cases/test_hc7_settlement_mismatch.py::test_hc7_report_is_repeatable`, `tests/hard_cases/test_hc7_settlement_mismatch.py::test_hc7_mock_payment_listed_and_matched`, `tests/hard_cases/test_hc7_settlement_mismatch.py::test_hc7_unknown_payment_resolved_from_settlement`, `tests/integration/reconciliation/test_sql_adapters.py`, `tests/integration/reconciliation/test_unknown_not_settled_real_payment.py::test_unsettled_unknown_is_refunded_through_payment_service` |
| FR-27 | US-27 Refund of a Completed Payment | Payment Processing (`src/payment/`), Accounts and Wallet (`src/wallet/`) | `tests/unit/wallet/test_service.py::test_credit_refund_creates_refund_entry`, `tests/unit/payment/services/test_refund.py::test_request_refund_creates_pending_request`, `tests/unit/payment/services/test_refund.py::test_approve_refund_credits_wallet_and_keeps_payment_completed`, `tests/unit/payment/services/test_refund.py::test_reject_refund_does_not_change_the_wallet`, `tests/unit/payment/services/test_refund.py::test_release_failed_payment_releases_hold_once`; `PaymentRefunded` is not yet accepted by the broker serializer (see `docs/event-topology.md`) |
| FR-28 | US-28 Admin Daily Totals | Payment Processing (`src/payment/`), Fees and Commissions (`src/fees/`) | `tests/unit/payment/services/test_reporting.py::test_daily_totals_completed_payments_commissions_and_sorted_failures`, `tests/unit/payment/services/test_reporting.py::test_daily_totals_empty_day_returns_zeroes`, `tests/unit/payment/services/test_reporting.py::test_daily_totals_uses_a_utc_calendar_day`, `tests/unit/payment/test_routes.py::test_daily_totals_returns_the_response_shape`, `tests/unit/fees/test_commission_service.py::test_total_for_payments_sums_only_the_given_payments` |
