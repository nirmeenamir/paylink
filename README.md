# PayLink

Bill-payment and wallet backend built with Python and FastAPI as a modular
monolith.

## Quick start: two commands

PowerShell:

```powershell
Copy-Item .env.example .env
docker compose up -d --build
```

bash:

```bash
cp .env.example .env
docker compose up -d --build
```

The `.env` file is required by Compose; the example contains development-only
credentials. This starts the API, PostgreSQL, RabbitMQ, both workers, and four
mock services; the app applies migrations and seeds the biller catalog and fee
rules before starting the API.

## What starts

| Service | Purpose | Host port |
|---|---|---|
| `app` | FastAPI application and API docs | `8000` |
| `db` | PostgreSQL application database | None (Compose network only) |
| `rabbitmq` | Message broker; management UI at `http://127.0.0.1:15672` (`paylink` / `paylink`, development credentials) | `127.0.0.1:15672` (AMQP port `5672` is internal to Compose) |
| `notifications-worker` | Consumes payment events and sends notifications | None |
| `reconciliation-worker` | Processes biller settlement requests and resolves eligible `UNKNOWN` payments | None |
| `electroco-mock` | ElectroCo biller mock | `127.0.0.1:9001` |
| `aquaco-mock` | AquaCo biller mock | `127.0.0.1:9002` |
| `topupnet-mock` | TopUpNet biller mock | `127.0.0.1:9003` |
| `sms-mock` | SMS provider mock | `127.0.0.1:9004` |
| `db-test` | Temporary PostgreSQL database for local integration tests; starts only with the `test` profile | `127.0.0.1:5433` |

## Try it

- API documentation: <http://localhost:8000/docs>
- Health check: <http://localhost:8000/health>
- Walkthrough: [docs/demo-flow.md](docs/demo-flow.md)
- Run the end-to-end demo helper: `python scripts/demo_flow.py`

## Run the tests

Unit tests with the CI coverage gate:

```powershell
& .\.venv\Scripts\python.exe -m pytest -m "not integration and not load" --cov --cov-config=.coveragerc --cov-report=term --cov-report=xml --cov-fail-under=70
```

Integration tests use `db-test` on `127.0.0.1:5433`. The Compose file does not
publish its RabbitMQ AMQP port to the host, so `RABBITMQ_URL` must point to a
broker already reachable from the host on the configured address. Clear an
inherited broker URL before invoking Compose:

```powershell
Remove-Item Env:RABBITMQ_URL -ErrorAction SilentlyContinue
docker compose --profile test up -d --wait db-test
$env:TEST_DATABASE_URL = 'postgresql+psycopg://paylink:paylink@127.0.0.1:5433/paylink_test'
$env:RABBITMQ_URL = 'amqp://paylink:paylink@127.0.0.1:5672/'
& .\.venv\Scripts\python.exe -m pytest -m integration -v --junitxml=integration-results.xml
```

Run the hard cases and NFR-3 resilience tests directly:

```powershell
& .\.venv\Scripts\python.exe -m pytest tests/hard_cases -v
& .\.venv\Scripts\python.exe -m pytest tests/nfr -q
```

The NFR-3 tests are integration tests; their evidence and limitations are in
[docs/nfr/nfr-3-resilience.md](docs/nfr/nfr-3-resilience.md). See
[tests/load/README.md](tests/load/README.md) for the Locust load-test harness.
CI enforces at least 70% coverage with `--cov-fail-under=70`.

## CI/CD and deployment

| CI job display name | What it does |
|---|---|
| `Lint and unit tests` | Runs Ruff and the unit suite with coverage and the 70% minimum. |
| `Integration tests (PostgreSQL)` | Runs migrations, integration tests, and writes the HC1–HC8 results to the job summary. |
| `Compose check and images` | Validates Compose, builds all images, smoke-starts the stack, checks health, and validates PowerShell syntax. |
| `Deploy (self-hosted)` | After the CI jobs succeed on a push to `main`, deploys on `[self-hosted, windows, paylink-deploy]` and runs the deployment health check. |

The separate `deploy-manual` workflow has the `Manual deploy (self-hosted)`
job on the same runner labels and accepts the `simulate_failure` input to
exercise rollback. See [docs/deployment.md](docs/deployment.md).

## Documentation map

- [Module cards](docs/module-cards/)
- [Architecture decisions](docs/adr/)
- [Event topology](docs/event-topology.md)
- [Mock contracts](docs/mock-contracts.md)
- [NFR evidence](docs/nfr/)
- [Deployment comparison](docs/deployment-comparison.md)
- [Deployment guide](docs/deployment.md)
- [Demo flow](docs/demo-flow.md)
- [Demo script](docs/demo-script.md)
- [Known issues](docs/known-issues.md)
- [Prompt log](docs/prompt-log.md)
- [TDD evidence](docs/tdd-evidence.md)
- [Patterns](docs/patterns/)

## Troubleshooting

- If a host `RABBITMQ_URL` variable leaks into Compose interpolation, remove it
  before running Compose: `Remove-Item Env:RABBITMQ_URL`.
- Ports `8000`, `9001`–`9004`, `5672`, or `15672` may already be in use.
- Docker Desktop must be running.
- On Windows, four DB-backed integration tests fail locally because async
  Psycopg needs the Selector event loop. Use CI on Linux as the reference for
  those tests.

## Team workflow

- Work on a branch, open a pull request, and have a teammate review and approve
  it before merging to `main`.
- Record AI use in [docs/prompt-log.md](docs/prompt-log.md).
