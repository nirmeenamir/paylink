# PayLink

Bill-payment and wallet backend (Python / FastAPI) built for the Year Work Project.

## Run it (two commands)

```bash
cp .env.example .env
docker compose up --build
```

On Windows PowerShell use `Copy-Item .env.example .env` for the first command.

Then open:

- Health check: http://localhost:8000/health
- API docs (Swagger): http://localhost:8000/docs

Stop with `Ctrl+C`, then `docker compose down`.

## Run the tests locally

```bash
pip install -r requirements.txt
pytest
```

Integration tests use an isolated, memory-backed PostgreSQL database. Start it
with the `test` profile:

```bash
docker compose --profile test up -d --wait db-test
pytest tests/integration
docker compose rm -sf db-test
```

The default test database is
`postgresql+psycopg://paylink:paylink@localhost:5433/paylink_test`. Override it
with `TEST_DATABASE_URL` if needed.

## Project layout

| Path | Content |
|---|---|
| `src/` | FastAPI application |
| `tests/` | Automated tests |
| `docs/requirements.md` | Requirements pack |
| `docs/design/` | Diagrams (PlantUML / Mermaid source) |
| `docs/prompt-log.md` | AI prompt log |
| `.github/workflows/ci.yml` | CI pipeline |

## CI

On every push and pull request GitHub Actions runs: ruff lint, pytest, docker compose config check, Docker image build.

## Team workflow

- Nobody pushes to `main`. Work on a branch, open a Pull Request, a teammate reviews and approves, then merge.
- Every use of AI is recorded in `docs/prompt-log.md`.

## Status

Phase 1: requirements, design, DevOps foundation.
