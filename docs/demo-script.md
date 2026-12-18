# PayLink 8-minute demo script

## Pre-demo checklist

- Docker Desktop is running.
- The self-hosted runner window shows **Listening for Jobs**.
- `docker compose -p paylink ps` shows every service running.
- The biller catalog and fee rules are seeded by app startup.
- Browser tabs are open to <http://localhost:8000/docs>, the GitHub Actions run
  https://github.com/nirmeenamir/paylink/actions/runs/50288798911 
- Rollback demo (deploy-manual, simulate_failure=true): https://github.com/nirmeenamir/paylink/actions/runs/50295367817, and
  <http://127.0.0.1:15672> (RabbitMQ; development credentials are in
  `.env.example`).
- A terminal is open at the repository root.
- The laptop is awake and Docker Desktop will remain running.

| Time | Segment | Exact command(s) / URL | What appears on screen | Say |
|---|---|---|---|---|
| 0:00–0:45 | Context | Open [docs/event-topology.md](event-topology.md). | The modular-monolith event map, with the Notifications and Reconciliation consumers. | “PayLink keeps the money path in one modular monolith; two independent consumers handle notifications and reconciliation.” |
| 0:45–2:45 | Pay a bill | `python scripts/demo_flow.py --only pay`; open <http://localhost:8000/docs>. To show notification evidence, use the read-only SQL below with the `payment_id` printed by the helper. | A completed ElectroCo payment and the available wallet balance before and after; the query shows the notification rows and delivery statuses. | “The mock confirms the bill, PayLink charges the amount and fee, and the completion event produces notification records.” |
| 2:45–4:15 | Refund a refusal | `python scripts/demo_flow.py --only fail`; use the same notification query with this run's `payment_id`. | `REFUNDED`, the restored wallet balance, and the `PaymentFailed` notification evidence. | “The biller refuses the request, so the hold is released and the customer balance is restored.” |
| 4:15–5:15 | Resolve `UNKNOWN` (optional; cut if over time) | `python scripts/demo_flow.py --only unknown`. The helper invokes `docker compose -p paylink exec -T reconciliation-worker python -m src.workers.reconciliation --run-now --day <today UTC>`. | The initial `UNKNOWN` and the final reconciled state, with wallet balances. | “The request timed out without reaching the mock; reconciliation finds no settlement and restores the held funds.” |
| 5:15–7:15 | CI/CD and rollback |  https://github.com/nirmeenamir/paylink/actions/runs/50295367817`Lint and unit tests`, `Integration tests (PostgreSQL)`, `Compose check and images`, and `Deploy (self-hosted)`. Then open `deploy-manual`, set `simulate_failure` to `true`, and run it. See [docs/deployment.md](deployment.md). | Coverage and the HC1–HC8 summary, the self-hosted deployment health check, and the manual workflow's intentional failure followed by the rollback result. The manual job is expected to report failure after the rollback demonstration. | “CI gates deployment; the self-hosted runner checks health, and the manual failure input exercises restoration of the last-good image set.” |
|           |                    |                                                                                                                                                                                                                                                                                                    |                                                                                                                                                                                                                                          |                                                                                                                                             |
|           |                    |                                                                                                                                                                                                                                     |                                                                                                                                                                                                                                          |                                                                                                                                             |
| 7:15–8:00 | Honest wrap-up | Open [docs/nfr/nfr-3-resilience.md](nfr/nfr-3-resilience.md), [docs/nfr/nfr-2-performance.md](nfr/nfr-2-performance.md), and [docs/known-issues.md](known-issues.md). | NFR-3's adapter/service-level evidence and limitations; NFR-2's full-path result: 7.68 completed payments/s against 100/s, a 92.32/s shortfall, with database connection-pool exhaustion observed. | “The resilience tests do not prove the full payment path under outage, and the full-path throughput target failed; these are measured limitations, not claims of production capacity.” |

Notification evidence query (replace `<payment-id>` with the helper's printed
ID):

```powershell
docker compose -p paylink exec -T db psql -U paylink -d paylink -c "SELECT template, channel, status, count(*) FROM notifications WHERE payment_id = '<payment-id>' GROUP BY template, channel, status ORDER BY template, channel;"
```

## If something fails live

- If the current Actions run is still in progress or fails, show the previous
  successful run instead
- If Docker Desktop or a mock is unavailable, stop the live scenario and use
  the last successful run's recorded output; do not claim a new successful
  result.