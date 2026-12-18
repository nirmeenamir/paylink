# NFR-2 Performance evidence

## Target

> 100 payments per second sustained for 1 minute against the mock billers.

The Payment and Wallet routers are mounted. `SCENARIO=payments` uses the real
API to register and authenticate customers, fund wallets, and submit unique
payment requests to a mock biller. Mock-biller and RabbitMQ-only scenarios
remain component-level evidence; the full payment-path result is reported
below.

## Method

The previously recorded component runs used health-checked Compose services.
Locust ran in
Docker, with a 10-second ramp followed by a 60-second measured window. The
mock-biller mix was 80% ElectroCo, 10% AquaCo, and 10% TopUpNet. Run 1 used
100 users at 1 request/second each. Runs 2 and 3 used 200 users at
`constant_throughput(0.5)` each, for a 100 request/second target, with a
spawn rate of 20 users/second. `AQUACO_FAST=true` was set for mock runs 1 and
2; it was absent for run 3, so AquaCo used its normal delay.

Events runs used 100 users at 1 publish/second each, targeting 100 events per
second. `AQUACO_FAST=true` was set on the Compose stack for these runs; it does
not affect the RabbitMQ publishing workload. The first events attempt failed because the publisher did not start within
30 seconds (`TimeoutError: RabbitMQ publisher did not start within 30 seconds`).
The next attempt used the
subprocess-based publisher but supplied no customer email. Its email
notifications ended `UNDELIVERED` after retries, leaving a queue backlog. The
load publisher now uses the synthetic reserved address `load@example.invalid`
so the mock notification worker can process the event without that retry
delay. The final events run was the second full attempt after the publisher
startup fix.

On 2026-12-18, the full-path smoke used 20 users and a 10-second measured
window. The NFR-2 run used 200 users, a 100 request/second target, a 10-second
ramp and a 60-second measured window against the real PayLink API and ElectroCo
mock. The isolated `paylink-load` project was used. At the time of this recorded run,
the app and workers needed a temporary local Compose override mounting
`./config` at `/app/config`; the current Dockerfile copies that directory into
the image.

Example command for the final events run (the run label and CSV prefix were
`events-run2-fixed-100users`):

```powershell
Remove-Item Env:RABBITMQ_URL -ErrorAction SilentlyContinue
docker compose -p paylink-load down -v --remove-orphans
$env:AQUACO_FAST = "true"
docker compose -p paylink-load up -d --build
# Wait for db, rabbitmq, app, electroco-mock, aquaco-mock, topupnet-mock,
# and sms-mock to become healthy; confirm both workers are running.
$repo = (Get-Location).Path
docker run --rm --network paylink-load_default -v "${repo}:/workspace" -w /workspace `
  -e PYTHONPATH=/workspace -e EVIDENCE_DIR=/workspace/docs/nfr/evidence `
  -e SCENARIO=events -e RUN_LABEL=events-run2-fixed-100users `
  -e TARGET_RATE=100 -e USER_COUNT=100 -e DURATION_SECONDS=60 `
  -e RABBITMQ_URL=amqp://paylink:paylink@rabbitmq:5672/ --entrypoint /bin/sh locustio/locust:2.48.0 `
  -c "python -m pip install -r /workspace/requirements.txt && locust -f /workspace/tests/load/locustfile.py --headless --users 100 --spawn-rate 10 --run-time 70s --csv /workspace/docs/nfr/evidence/events-run2-fixed-100users --csv-full-history"
# Repeated until the queue reaches zero:
docker compose -p paylink-load exec -T rabbitmq rabbitmqctl list_queues name messages
```

## Environment

- Host: Windows 11 Pro; Intel Core i7-9850H; 12 logical cores; 16,986,128,384
  bytes RAM.
- Docker Desktop reported 12 CPUs and 8,230,031,360 bytes memory.
- Locust image/version: `locustio/locust:2.48.0`; startup output reported
  Locust 2.48.0.
- Compose stack with mock billers; no real biller network was used.

## Results

| Run / scenario (users; mode) | Measured window: requests; response rate; errors; business rejections | Latency p50 / p95 / p99 | Queue drain | Verdict |
|---|---|---|---|---|
| Mock run 1 (100; fast) | 5,800; 96.67/s; 17 errors; N/A | 47.36 / 155.87 / 277.01 ms | N/A | FAIL; below target |
| Mock run 2 (200; fast) | 6,000; 100.00/s; 0 errors; N/A | 42.67 / 88.10 / 125.91 ms | N/A | PASS; component-level rate only |
| Mock run 3 (200; normal delay) | 5,696; 94.93/s; 0 errors; N/A | 3.31 / 3,016.43 / 3,824.93 ms | N/A | FAIL; below target |
| Events run 1 (100; fast) | 3,450; 57.50/s; 3,450 errors; N/A | 3.72 / 20.27 / 51.81 ms | Not measured | FAIL; publisher did not start |
| Events attempt 1 after startup fix (100; fast) | 5,990; 99.83/s; 0 errors; N/A | 47.37 / 85.25 / 127.63 ms | Not drained: 6,306 initially, 6,299 at the later check after 247.56 seconds | FAIL rate; drain NOT MEASURED |
| Events run 2 after email fix (100; fast) | 5,990; 99.83/s; 0 errors; N/A | 46.48 / 155.21 / 273.62 ms | 54.18 seconds to zero | FAIL rate; below target |
| Payment smoke (20; ElectroCo) | 52; 5.20/s; 0 errors; 0 business rejections | 370.87 / 818.28 / 1,068.97 ms | Queue later confirmed at zero | Smoke only; not the NFR profile |
| Full PayLink payment path (200; ElectroCo) | 493; 8.22/s; 4 errors (0.81%); 44 business rejections | 5,192.50 / 17,429.71 / 25,936.58 ms | 1,383 `SENT` notifications for 461 completed payments; queue at zero | FAIL; 461 completed DB rows/60s = 7.68/s, 92.32/s below target |

The final events run published 6,350 successful events over the full 70-second
run (including ramp); 5,990 were in the measured 60-second window. The measured
rate was below 100/s, so it does not meet the rate criterion. Its queue did
drain to `notifications.payment_events 0` in 54.18 seconds after the load
finished. The mock run 2 rate met the numeric target, but it is not evidence
that the PayLink payment path meets NFR-2. In the full-path run, a separate
database count by payment creation time found 461 `COMPLETED` and 49 `REJECTED`
payments in the 60-second interval. This timestamp-based count is not identical
to Locust's response-completion window; the corresponding 461 completed
payments each produced three `SENT` notification rows. The RabbitMQ
`notifications.payment_events` queue was at zero after the run. The NFR-2
criterion is therefore **FAIL**: the completed-payment rate was 7.68/s, a
shortfall of 92.32/s.

A separate 2,000-user provisioning attempt was also unsuccessful: 39 payment
requests in the measured window (0.65/s), 26 request errors (66.67%), p50
12,564.81 ms, p95 32,256.46 ms and p99 32,321.58 ms. App logs reported
`QueuePool limit of size 5 overflow 10 reached, connection timed out, timeout
30.00`; this points to app-side database connection-pool exhaustion during user
registration/setup, not mock-biller delay. The 200-user full-path run also
logged this pool timeout. No business-rule limits or thresholds were changed.

Raw CSV evidence: [mock run 1 summary](evidence/mocks-run1-100users-60s-summary.csv),
[mock run 2 summary](evidence/mocks-run2-200users-60s-summary.csv),
[mock run 3 summary](evidence/mocks-run3-200users-no-aquaco-fast-60s-summary.csv),
[events run 1 summary](evidence/events-run1-failed-60s-summary.csv),
[events attempt 1 summary](evidence/events-attempt1-backlog-100users-60s-summary.csv),
and [events run 2 summary](evidence/events-run2-fixed-100users-60s-summary.csv).
The new results are [20-user payment smoke](evidence/payments-smoke-electroco-20users-10s-summary.csv),
[200-user full-path NFR-2 run](evidence/payments-full-100rps-200users-60s-summary.csv)
and [2,000-user setup stress attempt](evidence/payments-full-100rps-2000users-60s-summary.csv).
The `events-run1-failed*` failures CSV records the publisher connection error;
the Locust output identified a 30-second publisher startup timeout.

## Limitations

These are development-laptop runs using Docker Desktop and mock services. They
do not include real biller network latency, provider capacity, or production
traffic. The full-path run used a reused isolated test stack after smoke and
setup attempts, a single app container, the default SQLAlchemy pool, and mock
billers. The 200-user run was also constrained by the existing per-user
velocity rule; no limit, fee or fraud configuration was tuned. The temporary
config mount was needed because the image omits `config/`. These results are
not production-capacity evidence. The temporary config mount was required by
the image used for this historical run; the current Dockerfile copies
`config/`.

**Owner/Reviewer: Nirmeen / Habiba**
