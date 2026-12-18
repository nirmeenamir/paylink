# PayLink load harness

The harness defines mock-biller, RabbitMQ-event and payment user classes. Set
`SCENARIO=mocks` or `SCENARIO=events`; `SCENARIO=payments` is rejected while
`PAYMENT_FLOW_READY=no`. Mock-biller results are component-level evidence only.
They do not measure the PayLink payment path.

`USER_COUNT` defaults to `TARGET_RATE`. Each user's
`constant_throughput` is `TARGET_RATE / USER_COUNT`: 100 users at a target rate
of 100 use 1 request per second per user; 200 users at the same target use 0.5
per second per user. The run starts users at the configured spawn rate for a
10-second ramp, then measures the following 60-second window. Requests are
counted by response completion time in that measured window.
Set `RUN_LABEL` to give the measured-window summary CSV a run-specific filename;
Locust's other CSVs use the `--csv` prefix.

For `SCENARIO=events`, Locust starts `event_publisher.py` as a local helper
process. Locust requests go to that helper, which publishes synthetic
`PaymentCompleted` events using `RabbitMqEventPublisher`. This keeps the async
RabbitMQ client outside Locust's gevent-patched process.

Locust is not part of `requirements-test.txt`. The `locustio/locust:2.48.0`
image provides Locust version 2.48.0; no separate Locust requirements file is
needed. The container installs the project's `requirements.txt`, which
provides the dependencies used by `RabbitMqEventPublisher`. Mount the
repository at `/workspace` and set `PYTHONPATH=/workspace`. Set
`AQUACO_FAST=true` when starting Compose and in the Locust container for the
fast AquaCo mode. Without it, the harness leaves AquaCo's configured normal
delay unchanged.

Example from Windows PowerShell after Compose services are healthy:

```powershell
$env:AQUACO_FAST = "true"
docker compose up -d --build
docker run --rm --network paylink_default `
  -v "${PWD.Path}:/workspace" -w /workspace `
  -e PYTHONPATH=/workspace -e EVIDENCE_DIR=/workspace/docs/nfr/evidence `
  -e SCENARIO=mocks -e TARGET_RATE=100 -e DURATION_SECONDS=60 `
  --entrypoint /bin/sh locustio/locust:2.48.0 `
  -c "python -m pip install -r /workspace/requirements.txt && locust -f /workspace/tests/load/locustfile.py --headless --users 100 --spawn-rate 10 --run-time 70s --csv /workspace/docs/nfr/evidence/mocks --csv-full-history"
```

For `events`, set `SCENARIO=events` and `--csv .../events`. After the run,
measure queue drain time by polling:

```powershell
docker compose exec -T rabbitmq rabbitmqctl list_queues name messages
```

Wait until `notifications.payment_events` reports zero messages and record the
elapsed time. The CSV output includes Locust's stats, full history, failures and
the summary for the measured window. The summary contains request rate, failure
rate and p50/p95/p99 latency. All identifiers and recipient fields are synthetic.
