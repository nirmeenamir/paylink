# NFR-2 Performance evidence

## Target

> 100 payments per second sustained for 1 minute against the mock billers.

The HTTP payment flow is not ready (`PAYMENT_FLOW_READY=no`). The `mocks`
scenario sends requests directly to mock biller pay endpoints and is
component-level evidence only. It does not measure PayLink payments, funds,
duplicate prevention, or the end-to-end payment path. Registration and login
routes are mounted, but registration calls `wallet.create_for_user` without
awaiting it; the wallet router is not mounted, and the payment router is also
not mounted.

## Method

Each run used a clean Compose stack and health-checked services. Locust ran in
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

Example command for the final events run (the run label and CSV prefix were
`events-run2-fixed-100users`):

```powershell
docker compose down -v
$env:AQUACO_FAST = "true"
docker compose up -d --build
# Wait for db, rabbitmq, app, electroco-mock, aquaco-mock, topupnet-mock,
# and sms-mock to become healthy; confirm both workers are running.
$repo = (Get-Location).Path
docker run --rm --network paylink_default -v "${repo}:/workspace" -w /workspace `
  -e PYTHONPATH=/workspace -e EVIDENCE_DIR=/workspace/docs/nfr/evidence `
  -e SCENARIO=events -e RUN_LABEL=events-run2-fixed-100users `
  -e TARGET_RATE=100 -e USER_COUNT=100 -e DURATION_SECONDS=60 `
  -e RABBITMQ_URL --entrypoint /bin/sh locustio/locust:2.48.0 `
  -c "python -m pip install -r /workspace/requirements.txt && locust -f /workspace/tests/load/locustfile.py --headless --users 100 --spawn-rate 10 --run-time 70s --csv /workspace/docs/nfr/evidence/events-run2-fixed-100users --csv-full-history"
# Repeated until the queue reaches zero:
docker compose exec -T rabbitmq rabbitmqctl list_queues name messages
```

## Environment

- Host: Windows 11 Pro; Intel Core i7-9850H; 12 logical cores; 16,986,128,384
  bytes RAM.
- Docker Desktop reported 12 CPUs and 8,230,031,360 bytes memory.
- Locust image/version: `locustio/locust:2.48.0`; startup output reported
  Locust 2.48.0.
- Compose stack with mock billers; no real biller network was used.

## Results

| Run / scenario (users; AquaCo mode) | 60-second window: requests; achieved rate; failures | Latency p50 / p95 / p99 | Queue drain | Verdict |
|---|---|---|---|---|
| Mock run 1 (100; fast) | 5,800; 96.67/s; 17 (0.29%) | 47.36 / 155.87 / 277.01 ms | N/A | FAIL; below target |
| Mock run 2 (200; fast) | 6,000; 100.00/s; 0 (0.00%) | 42.67 / 88.10 / 125.91 ms | N/A | PASS; component-level rate only |
| Mock run 3 (200; normal delay) | 5,696; 94.93/s; 0 (0.00%) | 3.31 / 3,016.43 / 3,824.93 ms | N/A | FAIL; below target |
| Events run 1 (100; fast) | 3,450; 57.50/s; 3,450 (100.00%) | 3.72 / 20.27 / 51.81 ms | Not measured | FAIL; publisher did not start |
| Events attempt 1 after startup fix (100; fast) | 5,990; 99.83/s; 0 (0.00%) | 47.37 / 85.25 / 127.63 ms | Not drained: 6,306 initially, 6,299 at the later check after 247.56 seconds | FAIL rate; drain NOT MEASURED |
| Events run 2 after email fix (100; fast) | 5,990; 99.83/s; 0 (0.00%) | 46.48 / 155.21 / 273.62 ms | 54.18 seconds to zero | FAIL rate; below target |
| Full PayLink payment path | No end-to-end payment was generated | NOT MEASURED | N/A | NOT MEASURED |

The final events run published 6,350 successful events over the full 70-second
run (including ramp); 5,990 were in the measured 60-second window. The measured
rate was below 100/s, so it does not meet the rate criterion. Its queue did
drain to `notifications.payment_events 0` in 54.18 seconds after the load
finished. The mock run 2 rate met the numeric target, but it is not evidence
that the PayLink payment path meets NFR-2.

Raw CSV evidence: [mock run 1 summary](evidence/mocks-run1-100users-60s-summary.csv),
[mock run 2 summary](evidence/mocks-run2-200users-60s-summary.csv),
[mock run 3 summary](evidence/mocks-run3-200users-no-aquaco-fast-60s-summary.csv),
[events run 1 summary](evidence/events-run1-failed-60s-summary.csv),
[events attempt 1 summary](evidence/events-attempt1-backlog-100users-60s-summary.csv),
and [events run 2 summary](evidence/events-run2-fixed-100users-60s-summary.csv).
The `events-run1-failed*` failures CSV records the publisher connection error;
the Locust output identified a 30-second publisher startup timeout.

## Limitations

These are development-laptop runs using Docker Desktop and mock services. They
do not include real biller network latency, provider capacity, or production
traffic. Mock-biller and RabbitMQ event-publishing results are component-level
only. The payment API is not implemented/wired, so the full payment path remains NOT
MEASURED.

**Owner/Reviewer: Nirmeen / Habiba**
