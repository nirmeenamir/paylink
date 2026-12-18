# PayLink deployment comparison

The comparison uses the Compose stack and prices supplied for AWS `us-east-1`,
Linux, on-demand, taken on 2026-12-17. The raw sample was taken after the services
started. `docker compose down -v` removed the pre-existing database volume that
had an unknown Alembic revision; the subsequent default-project stack passed its
health checks.

The stable idle `docker stats --no-stream` sample for the priced Compose services
was: app 84.41 MiB / 0.10% CPU; notifications-worker 54.25 MiB / 0.00%;
reconciliation-worker 57.00 MiB / 0.00%; PostgreSQL 62.27 MiB / 0.00%;
RabbitMQ 161.30 MiB / 0.16%. The four mock services are excluded because a cloud
deployment would call real billers. These are one-time idle observations, not
capacity requirements.

`scripts/deployment_cost.py` rounds the app, both workers, and RabbitMQ up to a
valid Fargate size. Each fits the minimum 0.25 vCPU / 0.5 GB task for this sample.
The measured PostgreSQL container is not counted as a Fargate task in Option C;
it is replaced by the RDS db.t3.micro rough floor. The baseline is one task for
each of the four Fargate components for 730 hours plus RDS. The busiest-day case
keeps that baseline and adds three replicas each of app and
notifications-worker for 24 hours, billed per second. Option B's price is for
one fixed VM and does not increase when processes are scaled on it.

Price sources: EC2 t3.medium, https://calculator.holori.com/aws/ec2/t3.medium and
https://www.doit.com/compute/spot/us-east-1/t3.medium; Fargate rates,
https://vantage.sh/blog/fargate-pricing and
https://aws.amazon.com/fargate/pricing/; valid Fargate sizes,
https://aws.amazon.com/fargate/pricing/; RDS db.t3.micro rough floor,
https://www.bytebase.com/dbcost/rds/instance/db.t3.micro.md. Prices must be re-checked on the provider pricing pages before submission; region and currency change them.

| Topic | A. Local Compose | B. One EC2 VM | C. Managed containers |
|---|---|---|---|
| Monthly cost | No separate cloud charge; laptop/runner cost NOT PRICED. Peak adds no machine, but capacity is not assured. | About $30.37/month for one t3.medium at $0.0416/hour. Same fixed charge at peak; the VM's capacity is unchanged. | Baseline about $49.04/month (four minimum Fargate tasks plus the $13 RDS rough floor). Busiest day about $50.82/month with the specified extra replicas. |
| Scaling | One machine only; cannot add machine capacity. | One machine; Compose replicas share the same 2 vCPU and 4 GiB. | App and notification tasks can scale separately; database and RabbitMQ still need capacity planning. |
| Availability/recovery | Single machine: laptop sleep stops service, with no failover. | One VM is a single failure domain; recovery requires restart or replacement. | Managed task replacement can recover failed tasks; database and broker recovery still require configured backups and recovery procedures. |
| Operational effort | Lowest setup effort, but the owner maintains Docker, host and backups. | Team maintains the VM, OS, Compose, updates and backups. | Provider manages the container runtime; the team still manages app, configuration, database and broker operations. |
| Security/data-residency risk | Self-hosted runner access and laptop protection matter; local storage location must be controlled. | VM access, patching and data location require review. | Check where data is stored and processed. For a regulated payments company in Egypt, obtain regulator and legal approval for the selected provider and region before sending payment data there. |
| Rollback | CI has no deploy/rollback job; rollback is documented in the pipeline task. | CI has no deploy/rollback job; rollback is documented in the pipeline task. | CI has no deploy/rollback job; rollback is documented in the pipeline task. |

**Not included:** storage, data transfer, load balancer, managed message-broker
service, backups, monitoring and support charges. The Fargate estimate runs
RabbitMQ as a task; it does not price a managed broker.

**Recommendation:** use local Compose for development only. For production, first
confirm Egypt data-residency and regulator requirements with the responsible
reviewers. If approved, compare a managed container deployment with a VM using
the same recovery and security requirements; the measurements here are idle
container sizing evidence, not proof either cloud option meets production load.
