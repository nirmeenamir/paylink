# PayLink CI and local deployment

> "on every push the pipeline builds, lints, runs all tests, reports coverage and builds the images. On main it deploys the full stack locally (self-hosted runner or compose on a team laptop), runs a health check, and documents a rollback step."

## Pipeline overview

| Requirement | Workflow step(s) |
|---|---|
| On every push, build and lint | `Lint` in **Lint and unit tests**; `Build all Compose images` in **Compose check and images** |
| Run all unit tests | `Unit tests with coverage` in **Lint and unit tests** |
| Run integration tests, including broker, reconciliation, and NFR-3 | `Integration tests` in **Integration tests (PostgreSQL)**, with PostgreSQL and RabbitMQ services |
| Run and report all eight hard cases | `Integration tests` runs the integration-marked HC1–HC8 tests with `-v`; `Summarize hard-case results` writes each result to the job summary |
| Report coverage and enforce the 70% gate | `Unit tests with coverage`; `Add coverage percentage to job summary`; `Upload coverage report` |
| Build all service images and smoke-start Compose | `Build all Compose images`; `Start Compose smoke stack`; `Check app and worker health`; `Stop Compose` in **Compose check and images** |
| Check PowerShell script syntax | `Check PowerShell script syntax` in **Compose check and images** |
| Deploy the full stack on pushes to `main` | `Deploy release` in **Deploy (self-hosted)**; the job needs all three existing CI jobs and runs on the `self-hosted`, `windows`, and `paylink-deploy` labels |
| Health-check a deployment | `Deploy release` invokes `scripts\healthcheck.ps1` |
| Document and exercise rollback | This document's [Rollback](#rollback) and [Demo procedure](#demo-procedure-for-rollback) sections; `Deploy release` handles and logs automatic rollback |
| Demonstrate rollback on demand | `Deploy release` in the `deploy-manual` workflow, using the same runner labels |

CI runs on `push` and `pull_request`. Integration-marked tests include the broker and reconciliation integration tests, `tests/nfr/test_nfr3_resilience.py`, and all eight files under `tests/hard_cases`. The integration job uses `pytest -m integration -v --junitxml=integration-results.xml`; the unit selector excludes integration and load tests. The manual load workflow remains separate.

The three existing job names are unchanged because they are required status checks. The deploy job is not configured as a required status check.

Compose tags the seven built services `paylink-<service>:<IMAGE_TAG>`: the app, both workers, and four mocks. The app and workers use the root `Dockerfile`; mocks use `mocks/Dockerfile`. The app image includes `config/business.yaml`, which the app loads at startup. PostgreSQL and RabbitMQ use their upstream images.

## How a deployment works

1. `deploy.ps1` requires the current directory to be the repository root and verifies `docker compose version`. It creates the deployment home (by default `$env:PAYLINK_DEPLOY_HOME` or `$env:USERPROFILE\.paylink-deploy`), sets `COMPOSE_PROJECT_NAME` (default `paylink`), and copies `.env.example` to `.env` only if `.env` is absent. Existing `.env` files are never overwritten.
2. The script reads `last-good-sha.txt` when present and appends a UTC `PLANNED` entry to `history.log`.
3. It sets `IMAGE_TAG` to the first 12 characters of the requested SHA, runs `docker compose build`, then starts or updates the whole stack with `docker compose up -d --remove-orphans --no-build`.
4. It runs `healthcheck.ps1` with a 180-second default timeout. On success, the full SHA becomes the new last-good SHA. The script logs `SUCCESS`, retains the newest three release tags per built image plus any in-use or last-good tag, and prints running image tags from `docker compose ps --format json`.
5. On a failed deployment with a prior last-good SHA, it sets `IMAGE_TAG` to that SHA's first 12 characters, restores the old images with `docker compose up -d --remove-orphans --no-build`, and runs the same health check. It logs `ROLLED BACK to <sha>` or `ROLLBACK FAILED` and exits with code 1 either way. If the first deployment fails, it runs `docker compose down --remove-orphans` without `-v`; the database volume is retained.
6. Rollback never runs `alembic downgrade` and never removes volumes. The Compose app startup runs `alembic upgrade head`, seeds the biller catalog, seeds fee rules, and then starts the API. Both seeds skip rows that already exist, so the startup sequence is safe to repeat.
7. `-DryRun` prints the planned Docker commands and exits 0 without executing Docker commands.

The script writes a short deployment summary, including the SHA, result, previous SHA, running tags, and health details, to the GitHub step summary when available. `-SimulateFailure` makes the health check request a nonexistent path, so the same failure and rollback path can be demonstrated honestly.

## Verified deployment

- First successful deploy: https://github.com/nirmeenamir/paylink/actions/runs/50288798911 commit : '8090838'
- - Rollback demo (deploy-manual, simulate_failure=true): https://github.com/nirmeenamir/paylink/actions/runs/50295367817. Result: the simulated deployment failure triggered a rollback, and the stack ended healthy on the last-good release `4b8579715e39b5570a60173138cd0d1668b27d6f`. Health check: `GET /health=200`; workers healthy with 0 restarts.


## Runner setup on Windows

Prerequisites:

- Docker Desktop installed and running with Linux containers and the WSL2 backend.
- The laptop stays awake and connected while it is expected to deploy; sleep stops the local stack and runner.
- The runner account can use Docker Desktop and the repository workspace.
- The runner account's PowerShell execution policy must allow Actions-generated scripts. The observed failure was: `File ...\_work\_temp\<guid>.ps1 cannot be loaded because running scripts is disabled on this system`. Fix it with `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned -Force`, then verify using `Get-ExecutionPolicy -List`.

In GitHub, open **Settings > Actions > Runners > New self-hosted runner > Windows x64**, follow the displayed setup instructions, and add the `paylink-deploy` custom label. Run the runner interactively from its installation directory with `.\run.cmd`; Docker Desktop runs in the user's session, and a Windows service account usually cannot access it. Installing the runner as a service is optional and untested. The registration token is secret and short-lived: do not commit or share it.

The first deploy builds all images and can take several minutes. Keep the laptop awake and Docker Desktop running throughout the build and deployment.

GitHub only sends a job to a self-hosted runner whose labels match the job's `runs-on` list. The automatic deploy job has those labels and only runs after a push to `main` succeeds in all three CI jobs. The manual rollback demo also targets this runner.

## Health check definition

`scripts\healthcheck.ps1` polls every 5 seconds until the configured timeout. It requires:

- `db`, `rabbitmq`, and `app` containers to be healthy.
- `GET http://localhost:8000/health` to return HTTP 200.
- `notifications-worker` and `reconciliation-worker` to be running, with no increase in either restart count during the check.
- At least one consumer for each queue, from `docker compose exec -T rabbitmq rabbitmqctl list_queues name consumers`: `notifications.payment_events` and `reconciliation.requests`.

It also requests `/openapi.json`; a 200 response and operation count are informational and do not determine health.

## Rollback

Automatic rollback uses the SHA in `last-good-sha.txt`, retags the Compose images through `IMAGE_TAG`, restores the prior stack, and rechecks its health. For a first-deploy failure, Compose is stopped without deleting the database volume. The deployment exits with code 1 even when rollback succeeds, because the requested release failed.

To redeploy the last good SHA manually:

```powershell
scripts\deploy.ps1 -Sha <last good sha>
```

To select a tagged image set directly:

```powershell
$env:IMAGE_TAG = '<tag>'
docker compose up -d --no-build
```

Database migrations are not reverted. Migrations must be additive and backward-compatible with the previous image so that restoring an older application image remains safe.

### Demo procedure for rollback

1. In GitHub, run the **deploy-manual** workflow and set `ref` to the desired revision (default `main`).
2. Set `simulate_failure` to `true`.
3. Show `SIMULATED FAILURE (demo only)`, the 404 from the nonexistent health-check path, the failed release result, and `ROLLBACK: restoring last-good release ...` in the log.
4. Show the successful health check after restoration, `ROLLED BACK to <sha>` in the summary, and the `paylink-*:release-<previous>` images in `docker compose ps`.

The simulated workflow is expected to report a failed job because the deployment intentionally exits 1 after rollback.

## Security notes

- A self-hosted runner on a personal laptop has access to that machine and its Docker daemon; protect the account and limit repository access.
- RabbitMQ's management port is bound to `127.0.0.1:15672`, not exposed on the laptop's network interfaces.
- Compose defaults and `.env.example` contain development-only credentials. Override them for any non-development use; do not treat them as production secrets.
- `.env` and `.deploy/` are ignored by Git. Never commit `.env` or runner registration credentials.

## Known limitations

- This is a single-machine deployment with no high availability.
- Replacing containers is not a downtime-free deployment.
- Laptop sleep, shutdown, network loss, or Docker Desktop failure interrupts the stack and the runner.
- There is no production secrets manager; this workflow is for a local team deployment with development credentials.
- Database schema changes must remain backward-compatible because rollback restores application images, not database state.

## Rehearsal log (2026-12-18, author's laptop)

This rehearsal ran on `DESKTOP-2I5ASB4` with the isolated Compose project `paylink-rehearsal` and a temporary `PAYLINK_DEPLOY_HOME`. The actual command outputs are excerpted below; the deployment script output and `docker compose ps --format json` were captured during the run.

```text
a) dry run: exit code 0
DRY RUN: no Docker commands will be executed.
- SHA: 2b310087b03a46ef5c74f262cd15c9417d382556
- Result: DRY RUN

b) release A: exit code 0
GET /openapi.json returned 200; operations: 24 (informational).
Deployment succeeded for release-a-a1b2c3d4e5f6.
Health details: db=True, rabbitmq=True, app=True, GET /health=200, notifications-worker=True restarts=0, reconciliation-worker=True restarts=0, notifications.payment_events consumers=1, reconciliation.requests consumers=1
Running image tags: app=paylink-app:release-a-a1, aquaco-mock=paylink-aquaco-mock:release-a-a1, db=postgres:16-alpine, electroco-mock=paylink-electroco-mock:release-a-a1, notifications-worker=paylink-notifications-worker:release-a-a1, rabbitmq=rabbitmq:3.13-management-alpine, reconciliation-worker=paylink-reconciliation-worker:release-a-a1, sms-mock=paylink-sms-mock:release-a-a1, topupnet-mock=paylink-topupnet-mock:release-a-a1

c) release B: exit code 0
Deployment succeeded for release-b-b1c2d3e4f5a6.
- Previous SHA: release-a-a1b2c3d4e5f6
- Result: SUCCESS

Service               Image                                      State
app                   paylink-app:release-b-b1                   running
aquaco-mock           paylink-aquaco-mock:release-b-b1           running
db                    postgres:16-alpine                         running
electroco-mock        paylink-electroco-mock:release-b-b1        running
notifications-worker  paylink-notifications-worker:release-b-b1  running
rabbitmq              rabbitmq:3.13-management-alpine            running
reconciliation-worker paylink-reconciliation-worker:release-b-b1 running
sms-mock              paylink-sms-mock:release-b-b1              running
topupnet-mock         paylink-topupnet-mock:release-b-b1         running

d) simulated release C: exit code 1 (expected)
SIMULATED FAILURE (demo only)
GET /openapi.json returned 200; operations: 24 (informational).
Health details: db=True, rabbitmq=True, app=True, GET /__paylink_simulated_failure__=404, notifications-worker=True restarts=0, reconciliation-worker=True restarts=0, notifications.payment_events consumers=1, reconciliation.requests consumers=1
ROLLBACK: restoring last-good release release-b-b1c2d3e4f5a6.
Stack ended healthy on rollback release-b-b1c2d3e4f5a6.
- Result: ROLLED BACK to release-b-b1c2d3e4f5a6 (deployment failed)
- Previous SHA: release-b-b1c2d3e4f5a6

After rollback, `docker compose ps --format json` showed all seven built services running with their `release-b-b1` images; `db` and `rabbitmq` were also running.

e) `history.log`:
2026-12-18T12:56:37Z release-a-a1b2c3d4e5f6 PLANNED
2026-12-18T12:57:16Z release-a-a1b2c3d4e5f6 SUCCESS
2026-12-18T12:57:17Z release-b-b1c2d3e4f5a6 PLANNED
2026-12-18T12:57:45Z release-b-b1c2d3e4f5a6 SUCCESS
2026-12-18T12:57:47Z release-c-c1d2e3f4a5b6 PLANNED
2026-12-18T12:58:14Z release-c-c1d2e3f4a5b6 FAILED
2026-12-18T12:58:38Z release-b-b1c2d3e4f5a6 ROLLED BACK to release-b-b1c2d3e4f5a6

`last-good-sha.txt`: `release-b-b1c2d3e4f5a6`

Cleanup ran as `docker compose -p paylink-rehearsal down -v --remove-orphans`; a subsequent `docker compose -p paylink-rehearsal ps -a` showed no containers.
```
