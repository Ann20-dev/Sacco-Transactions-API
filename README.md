# SACCO Transactions API

A small FastAPI service that simulates SACCO (Savings and Credit Cooperative) member
transactions, built as an end-to-end DevOps project: database migrations with
Liquibase, a hardened container image, CI with code-quality and vulnerability gates,
Kubernetes, Ansible on AWS, and Prometheus/Grafana monitoring.

> **Mock data only.** The service stores fake members (name, phone, balance) and never
> handles real payment details: no card numbers, bank accounts or M-Pesa credentials.

![CI](https://github.com/Ann20-dev/Sacco-Transactions-API/actions/workflows/ci.yml/badge.svg)
[![Quality Gate](https://sonarcloud.io/api/project_badges/measure?project=YOUR_SONARCLOUD_ORG_sacco-transactions-api&metric=alert_status)](https://sonarcloud.io/summary/new_code?id=YOUR_SONARCLOUD_ORG_sacco-transactions-api)

## Contents

- [Architecture](#architecture)
- [API](#api)
- [Run it locally (Docker Compose)](#run-it-locally-docker-compose)
- [Database migrations (Liquibase)](#database-migrations-liquibase)
- [Tests and linting](#tests-and-linting)
- [CI pipeline](#ci-pipeline)
- [Kubernetes (kind)](#kubernetes-kind)
- [AWS with Ansible (optional)](#aws-with-ansible-optional)
- [Monitoring](#monitoring)
- [Screenshots](#screenshots)
- [What I learned / challenges](#what-i-learned--challenges)

## Architecture

```mermaid
flowchart LR
    dev[Developer] -- git push --> gh[GitHub]

    subgraph CI["GitHub Actions (or Jenkins)"]
        lint[Ruff lint] --> test[pytest<br/>SQLite + Postgres]
        test --> sonar[SonarCloud scan]
        test --> build[Docker build]
        build --> trivy[Trivy scan]
        trivy --> push[Push image]
    end
    gh --> CI
    push --> reg[(GHCR / Docker Hub)]

    subgraph K8S["Kubernetes (kind locally / k3s on EC2)"]
        svc[Service :30080] --> pod1[sacco-api pod]
        svc --> pod2[sacco-api pod]
        pod1 -. initContainer .-> lb[Liquibase update]
        pod2 -. initContainer .-> lb
        lb --> pg[(PostgreSQL)]
        pod1 --> pg
        pod2 --> pg
        cm[ConfigMap] -.-> pod1
        sec[Secret] -.-> pod1
    end
    reg --> K8S

    subgraph MON[Monitoring]
        prom[Prometheus] -- scrape /metrics --> svc
        prom --> alert[Alert: error rate > 5%]
        graf[Grafana] --> prom
        graf --> loki[Loki]
        promtail[Promtail] -- container logs --> loki
    end

    ansible[Ansible] -- provision + deploy --> ec2[EC2 + Docker + k3s]
```

| Layer | Tooling |
|---|---|
| App | Python 3.12, FastAPI, SQLAlchemy 2, prometheus_client |
| Database | PostgreSQL 16, schema managed by **Liquibase** changesets |
| Container | Multi-stage Dockerfile, non-root user (UID 10001), read-only root FS |
| CI | GitHub Actions + Jenkinsfile: Ruff, pytest, SonarCloud, Trivy, push to GHCR |
| Orchestration | Kubernetes manifests (kind) + Helm chart, 2 replicas, probes on `/health` |
| Cloud | Ansible: EC2 + Docker + k3s, with a teardown playbook |
| Observability | Prometheus, Grafana dashboard, alert rule, Loki logs |

## API

Interactive docs at `http://localhost:8000/docs` once running.

| Method | Path | Description |
|---|---|---|
| `POST` | `/members` | Create a member `{"full_name", "phone"}` |
| `GET` | `/members/{id}` | Member details |
| `POST` | `/members/{id}/deposit` | Deposit `{"amount": "500.00"}` |
| `POST` | `/members/{id}/withdraw` | Withdraw. Returns `400` on insufficient funds |
| `GET` | `/members/{id}/balance` | Current balance |
| `GET` | `/members/{id}/transactions` | Transaction history (newest first) |
| `GET` | `/health` | Liveness/readiness. Checks the DB connection, `503` if it is down |
| `GET` | `/metrics` | Prometheus metrics |

Design notes:
- Amounts are `Decimal` / `NUMERIC(14,2)`, never floats.
- Deposits and withdrawals lock the member row (`SELECT ... FOR UPDATE`) so two
  concurrent withdrawals can't both pass the balance check. A `CHECK (balance >= 0)`
  constraint in the database is the final safety net.
- Metrics use the route template (`/members/{member_id}/deposit`) as a label, not
  the raw URL, so label cardinality stays bounded.

Custom metrics:

| Metric | Type | Labels |
|---|---|---|
| `http_requests_total` | counter | `method`, `path`, `status` |
| `http_request_duration_seconds` | histogram | `method`, `path` |
| `sacco_transactions_total` | counter | `type`, `outcome` |
| `sacco_transaction_amount_total` | counter | `type` |
| `sacco_members_created_total` | counter | |

## Run it locally (Docker Compose)

Prerequisites: Docker with the Compose plugin.

```bash
cp .env.example .env              # optional; defaults work for local use
docker compose up -d --build      # db -> liquibase migrate -> api
curl localhost:8000/health

# Try it
curl -s -X POST localhost:8000/members -H 'Content-Type: application/json' \
  -d '{"full_name":"Jane Wanjiku","phone":"+254711111111"}'
curl -s -X POST localhost:8000/members/1/deposit -H 'Content-Type: application/json' -d '{"amount":"2500"}'
curl -s -X POST localhost:8000/members/1/withdraw -H 'Content-Type: application/json' -d '{"amount":"700"}'
curl -s localhost:8000/members/1/balance
```

Start order is enforced by Compose: the `migrate` container waits for Postgres to be
healthy, and the API only starts after migrations finish successfully.

## Database migrations (Liquibase)

Changesets live in [`liquibase/changelog`](liquibase/changelog):

| Changeset | What it does |
|---|---|
| `001-create-members` | `members` table, unique member number, `balance >= 0` check |
| `002-create-transactions` | `transactions` table, FK to members, type/amount checks, index |
| `003-seed-mock-members` | Two demo members (`context: dev` only) |

The app never creates tables itself. Liquibase owns the schema everywhere: in
Compose, as a Kubernetes initContainer, and in CI, where the changelog is applied to
a fresh Postgres before the tests run against it.

```bash
# Run Liquibase commands by hand against the Compose database
docker compose run --rm migrate --changelog-file=db.changelog-master.yaml \
  --search-path=/liquibase/changelog --url=jdbc:postgresql://db:5432/sacco \
  --username=sacco --password=sacco history

# Roll back the last changeset
docker compose run --rm migrate ... rollback-count 1
```

To change the schema, add a new file (e.g. `004-add-member-email.yaml`) and include
it in `db.changelog-master.yaml`. Never edit a changeset that has already run:
Liquibase checksums it and will refuse to continue.

## Tests and linting

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
ruff check . && ruff format --check .
pytest                                    # SQLite, no services needed

# Against the Liquibase-migrated Postgres from docker compose
TEST_DATABASE_URL=postgresql+psycopg://sacco:sacco@localhost:5432/sacco pytest
```

> The Postgres run truncates the `members` and `transactions` tables. Point it at a
> throwaway database.

## CI pipeline

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs on every push and PR:

1. **Lint & test**: Ruff lint + format check, apply Liquibase migrations to a Postgres
   service container, then pytest against SQLite *and* the migrated Postgres. Coverage
   is uploaded as an artifact.
2. **SonarCloud**: static analysis plus coverage, from `sonar-project.properties`.
3. **Image**: build, then **Trivy** scan (fails on fixable HIGH/CRITICAL CVEs, SARIF
   uploaded to the GitHub Security tab), then push to GHCR tagged with the short SHA,
   branch, semver tag and `latest` on the default branch.

One-time setup:
1. Sign in to [sonarcloud.io](https://sonarcloud.io) with GitHub, import the repo, and
   set **Analysis Method → GitHub Actions** (turn *Automatic Analysis* off).
2. Put your organization and project key in `sonar-project.properties`.
3. Add a repo secret `SONAR_TOKEN` (Settings → Secrets and variables → Actions).
4. GHCR needs no secret: the workflow uses the built-in `GITHUB_TOKEN`. After the
   first push, make the package public under your profile → Packages if you want
   kind/k3s to pull it without credentials.

**Jenkins:** the [`Jenkinsfile`](Jenkinsfile) runs the same stages (Docker agent for
tests, sonar-scanner-cli, Trivy, push to Docker Hub on `main`). The credentials it
expects are listed at the top of the file.

## Kubernetes (kind)

Prerequisites: [kind](https://kind.sigs.k8s.io/) and kubectl.

```bash
scripts/kind-up.sh        # creates the cluster, builds + loads the image, deploys app + monitoring
curl localhost:8080/health
kubectl -n sacco get pods
kubectl -n monitoring get pods
scripts/kind-down.sh      # delete the cluster
```

Set `MONITORING=0` to deploy only the app. The kind port mappings are fixed when the
cluster is created, so if you created the cluster before monitoring was added, run
`scripts/kind-down.sh` first.

What gets deployed ([`k8s/`](k8s)):
- **Deployment**: 2 replicas, rolling update with `maxUnavailable: 0`, non-root,
  read-only root filesystem, all capabilities dropped, resource requests/limits.
- **Probes**: startup, readiness and liveness all hit `/health`. Because `/health`
  checks the database, a pod that loses its DB connection is taken out of the Service
  until it recovers.
- **initContainer**: runs `liquibase update` before the API starts. Liquibase's
  `DATABASECHANGELOGLOCK` table stops the two replicas from migrating at the same time.
- **ConfigMap** (non-secret settings) and **Secret** (DB credentials).
- **Service**: NodePort 30080, mapped to `localhost:8080` by the kind config.
- **Postgres StatefulSet** with a PVC, for the local cluster only.
- **Monitoring** ([`k8s/monitoring/`](k8s/monitoring), namespace `monitoring`):
  Prometheus finds the API pods through the Kubernetes API using the
  `prometheus.io/*` pod annotations; a Promtail DaemonSet ships the API containers'
  logs to Loki; Grafana loads the same dashboard as Docker Compose. Prometheus and
  Promtail can only list pods in the `sacco` namespace (a Role, not a ClusterRole).
  The dashboard, Grafana provisioning and alert rules are shared with Docker Compose:
  `kind-up.sh` turns the files in `monitoring/` into ConfigMaps.

**Helm (optional):** [`helm/sacco-api`](helm/sacco-api) packages the API for an existing
Postgres:

```bash
cp liquibase/changelog/db.changelog-master.yaml liquibase/changelog/changes/*.yaml helm/sacco-api/changelog/
helm install sacco helm/sacco-api -n sacco \
  --set image.repository=ghcr.io/ann20-dev/sacco-transactions-api \
  --set database.existingSecret=sacco-db-credentials
```

## AWS with Ansible (optional)

[`ansible/provision.yml`](ansible/provision.yml) creates a security group (SSH and the
API port open only to your IP) and an Ubuntu 24.04 `t3.small` instance with IMDSv2
enforced. It then installs Docker and k3s, and deploys the same manifests using the
image from GHCR.

```bash
cd ansible
python3 -m venv .venv && . .venv/bin/activate
pip install ansible-core boto3
ansible-galaxy collection install -r requirements.yml
aws configure                    # or: aws login
# edit group_vars/all.yml: allowed_cidr, key_name, ssh_private_key, app_image
ansible-playbook provision.yml
ansible-playbook teardown.yml   # terminates the instance + deletes the SG, then verifies
```

> **Cost:** a `t3.small` is not free-tier eligible (roughly US$0.02/hour). Run
> `teardown.yml` as soon as you've taken your screenshots. It finds resources by the
> `Project` tag and fails loudly if anything is still running.

## Monitoring

```bash
docker compose --profile monitoring up -d
scripts/load-test.sh http://localhost:8000 300   # generate traffic
```

On kind, `scripts/kind-up.sh` deploys the same stack; use
`scripts/load-test.sh http://localhost:8080 300` for traffic. The host ports differ so
both can run at once:

| UI | Docker Compose | kind |
|---|---|---|
| Grafana (admin / `admin`; Compose uses `GRAFANA_ADMIN_PASSWORD` if set) | http://localhost:3000 | http://localhost:3001 |
| Prometheus | http://localhost:9090 | http://localhost:9091 |
| Alerts | http://localhost:9090/alerts | http://localhost:9091/alerts |

The **SACCO API** dashboard is provisioned automatically and shows:
request rate, error rate (4xx/5xx), p50/p95/p99 response time, transaction volume by
type and outcome, transaction value, and API logs from Loki.

**Alert rule** ([`monitoring/prometheus/alerts.yml`](monitoring/prometheus/alerts.yml)):
`SaccoApiHighErrorRate` fires when more than 5% of requests return 5xx over 5 minutes,
sustained for 2 minutes. `SaccoApiDown` fires when the scrape target disappears.

To see the error alert fire: `docker compose stop db`, keep sending requests for a
few minutes (they return 5xx), and watch http://localhost:9090/alerts.

## Screenshots

Add your own screenshots to `docs/screenshots/` with these names:

| | |
|---|---|
| Pipeline passing | ![CI](docs/screenshots/ci-pipeline.png) |
| SonarCloud report | ![SonarCloud](docs/screenshots/sonarcloud.png) |
| Trivy results | ![Trivy](docs/screenshots/trivy.png) |
| Grafana dashboard | ![Grafana](docs/screenshots/grafana.png) |
| Alert firing | ![Alert](docs/screenshots/alert.png) |
| Pods running on kind | ![kubectl](docs/screenshots/kubectl-pods.png) |

## What I learned / challenges

<!-- Write this section in your own words; interviewers will ask about it.
     Prompts to get you started:
     - Why Liquibase instead of letting the app create tables? What happens if two
       pods run migrations at once, and how does the lock table handle it?
     - Why does /health check the database, and what's the trade-off of using the same
       endpoint for liveness and readiness?
     - Which CVEs did Trivy find first, and how did you fix them (base image, pinning)?
     - What did SonarCloud flag?
     - Why use route templates instead of raw paths as metric labels (cardinality)?
     - Why does money use Decimal/NUMERIC, and why lock the row on withdraw?
     - Anything that broke and took you a while: probes, image pulls in kind,
       kustomize load restrictions, k3s on a small instance, etc.
-->

## Project layout

```
app/                  FastAPI app (main, models, schemas, metrics, config)
tests/                pytest suite
liquibase/changelog/  Liquibase master changelog + changesets
Dockerfile            Multi-stage, non-root image
docker-compose.yml    db + migrate + api (+ monitoring profile)
.github/workflows/    GitHub Actions CI
Jenkinsfile           Same pipeline for Jenkins
k8s/                  Kubernetes manifests (kustomize); k8s/monitoring/ for the kind cluster
helm/sacco-api/       Helm chart
ansible/              EC2 + k3s provisioning and teardown
monitoring/           Prometheus config + alert rules, Grafana provisioning, Promtail
scripts/              kind up/down, load generator
```
