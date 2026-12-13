# PayLink mock servers

Fake billers and SMS provider for local development, automated tests and the demo.
The contract is `docs/mock-contracts.md` (v1.7). If the contract and this file disagree, the contract wins.

| Mock | Compose service | Port | Module |
|---|---|---|---|
| ElectroCo (API v1) | `electroco-mock` | 9001 | `mocks.electroco.app` |
| AquaCo | `aquaco-mock` | 9002 | `mocks.aquaco.app` |
| TopUpNet | `topupnet-mock` | 9003 | `mocks.topupnet.app` |
| SMS provider | `sms-mock` | 9004 | `mocks.sms.app` |

## Run with docker compose

```
docker compose up -d --build
docker compose ps
```

All four mocks should be `healthy`. Their ports are published on `127.0.0.1` only. Inside compose, the app reaches them by service name, for example `http://electroco-mock:9001`.
Set `AQUACO_FAST=true` in `.env` for automated tests and the load test, so AquaCo answers instantly.

## Run one mock without Docker

```
pip install -r mocks/requirements.txt
uvicorn mocks.electroco.app:app --port 9001
```

## Control examples (PowerShell)

```
Invoke-RestMethod -Method Post -Uri http://localhost:9001/_control/behavior -ContentType "application/json" -Body '{"mode":"delay","delay_seconds":12}'
Invoke-RestMethod -Method Post -Uri http://localhost:9001/_control/reset
Invoke-RestMethod http://localhost:9004/_control/requests
Invoke-RestMethod "http://localhost:9001/_control/settlement?date=2026-12-10"
```

## Tests

```
pytest tests/mocks
```
