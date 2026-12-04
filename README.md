# 🍽️ Landars Food Platform

![Landars Food Logo](landars_food/landars_food_logo/landars_food_logo.svg)

A comprehensive, enterprise-grade food delivery platform built with modern technologies, featuring a Django REST API backend, Next.js frontend, PostgreSQL database, and advanced security features.

## 📋 Table of Contents

- [Overview](#overview)
- [Features](#features)
- [Architecture](#architecture)
- [Project Structure](#project-structure)
- [Prerequisites](#prerequisites)
- [Installation](#installation)
- [Configuration](#configuration)
- [Usage](#usage)
- [API Documentation](#api-documentation)
- [Security Features](#security-features)
- [Backup & Recovery](#backup--recovery)
- [Deployment & CI/CD](#deployment--cicd)
- [Development](#development)
- [Testing](#testing)
- [Monitoring & Logging](#monitoring--logging)
- [Contributing](#contributing)
- [License](#license)
- [Support](#support)

## 🎯 Overview

Landars Food Platform is a full-stack food delivery application designed for restaurants and food businesses. It provides a complete solution for managing orders, customers, products, and payments with enterprise-grade security and scalability.

### Key Highlights

- **Modern Tech Stack**: Django 5.2, Next.js 15, PostgreSQL, Docker
- **Enterprise Security**: JWT authentication, rate limiting, account lockout
- **Advanced Backup**: Point-in-Time Recovery (PITR) with WAL archiving
- **Zero-downtime releases**: blue/green deploys from GitHub Actions, rollback to any built commit

## ✨ Features

### 🔐 Authentication & Security

- **JWT-based Authentication** with token rotation and blacklisting
- **Email Verification** with secure token management
- **Password Reset** with enhanced security and rate limiting
- **Account Lockout** protection against brute force attacks
- **Rate Limiting** for API endpoints and authentication
- **Security Audit Logging** with comprehensive monitoring

### 🛒 E-commerce Features

- **Product Management** with categories and subcategories
- **Shopping Cart** with persistent storage
- **Wishlist** functionality
- **Order Management** with status tracking
- **Payment Integration** with secure payment information storage
- **Invoice Generation** with PDF export

### 👤 User Management

- **Custom User Model** with email and name authentication
- **User Profiles** with address and contact information
- **Payment Methods** management
- **Order History** and tracking
- **Email Notifications** for verification and password reset

### 🗄️ Database Features

- **PostgreSQL** with advanced configuration
- **Point-in-Time Recovery** (PITR) for data protection
- **Automated Backups** with S3 integration
- **Database Migrations** with conflict resolution
- **Performance Optimization** with proper indexing

### 🚀 DevOps & CI/CD

- **GitHub Actions CI** - backend tests inside the production image, frontend lint/types/jest/build, `nginx -t`, shellcheck and a safety lint for the deploy scripts
- **Blue/green releases** - the new version starts next to the old one, nginx is reloaded (not restarted) to switch
- **Automatic recovery** - a failed release leaves or puts the previous version back; rollback = redeploy an older commit
- **Pre-release backup** - every release takes and verifies a `pg_dump` first
- **Docker images tagged by commit SHA** on Docker Hub (single platform, `linux/amd64` by default)
- **Nginx reverse proxy** with TLS
- **SHA-pinned GitHub Actions**, kept current by a weekly Dependabot PR

## 🏗️ Architecture

```mermaid
graph TB
    subgraph "Frontend Layer"
        A[Next.js Frontend<br/>Port 3000]
    end

    subgraph "Backend Layer"
        B[Django REST API<br/>Gunicorn, port 8000]
        G[Celery workers + beat]
        C[PostgreSQL Database<br/>Port 5432]
        H[Redis<br/>broker + cache]
    end

    subgraph "Infrastructure Layer"
        D[Nginx Reverse Proxy<br/>Port 80/443]
        E[Docker Containers]
        F[AWS S3 Storage]
    end

    D --> A
    D --> B
    B --> C
    B --> H
    G --> H
    G --> C
    B --> F

    style A fill:#61dafb
    style B fill:#092e20
    style C fill:#336791
    style D fill:#009639
```

## 📁 Project Structure

```
FoodPlatform/
├── .github/
│   ├── workflows/             # CI, Deploy, Deploy rehearsal, Server preflight, Harden Postgres
│   ├── actions/ssh-setup/     # composite action: SSH to the production server
│   ├── ci/                    # backend test gate, CI env placeholders, known failures
│   └── dependabot.yml         # weekly SHA-pin updates for GitHub Actions (PR into dev)
├── backend/                   # Django REST API (Python 3.12)
│   ├── account/               # users, auth, profiles
│   ├── api/                   # catalog, cart, orders, checkout
│   ├── backend/               # settings, urls, Celery app
│   ├── billing/ shipping/ festival/ notifications/ reconciliation/
│   ├── templates/             # email templates
│   └── requirements.txt
├── frontend-marketplace/      # Next.js 15 storefront (Node 24)
│   ├── src/                   # app router pages, components, hooks, utils
│   └── e2e/                   # Playwright tests
├── deploy/                    # release machinery that runs on the server
│   ├── deploy.sh lib.sh       # blue/green release (see docs/CICD_RUNBOOK.md)
│   ├── db-harden.sh           # pg_hba hardening used by the Harden Postgres workflow
│   ├── guard_migrations.py    # refuses breaking migrations during a release
│   ├── compose/               # slot.yml (blue/green app tier), edge.yml (nginx)
│   └── tests/                 # lint.sh (safety lint), rehearsal.sh, run-local.sh
├── docs/CICD_RUNBOOK.md       # CI/CD and operations runbook (Russian)
├── management/                # backup, health-check and maintenance scripts
├── nginx/                     # nginx image and config
├── postgresql/                # PostgreSQL image and config
└── docker-compose.yml         # full stack for development; postgres + redis on the server
```

## 🔧 Prerequisites

- **Docker** with the **Compose v2** plugin (`docker compose`)
- **Node.js 24** and npm, to work on the frontend outside Docker (CI and the image use Node 24)
- **Git**

Python is not needed on the host: the backend runs and is tested inside its Docker image (Python 3.12).

## 🚀 Installation

### 1. Clone the repository

```bash
git clone <repository-url>
cd FoodPlatform
git checkout dev
```

### 2. Create `.env`

There is no `.env.example` in the repository. Create `.env` in the project root with the variables listed under
[Configuration](#configuration).

### 3. Start the stack

```bash
docker compose up -d --build
docker compose ps
```

`static-init` collects static files on start; `backend`, `celery`, `celery-email`, `celery-beat`,
`frontend-marketplace`, `nginx`, `postgres` and `redis` follow.

### 4. Database setup

```bash
docker compose exec backend python manage.py migrate
docker compose exec backend python manage.py createsuperuser
```

## ⚙️ Configuration

### Environment Variables

Create a `.env` file in the project root with the following variables:

```env
# Database Configuration
POSTGRES_DB=landarsfood
POSTGRES_USER=landarsfood
POSTGRES_PASSWORD=your_secure_password
POSTGRES_HOST=postgres
POSTGRES_PORT=5432

# Django Configuration
SECRET_KEY=your_django_secret_key
DEBUG=False
ALLOWED_HOSTS=localhost,your-domain.com

# API Configuration
URL_BASE=https://your-domain.com
NEXT_PUBLIC_API_BASE_URL=https://your-domain.com/api

# Next.js: stable Server Action encryption (optional; prevents "Failed to find Server Action" after redeploys).
# Generate once: node -e "console.log(require('crypto').randomBytes(32).toString('base64'))"
# NEXT_SERVER_ACTIONS_ENCRYPTION_KEY=<base64-32-bytes>

# Email Configuration
EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_USE_TLS=True
EMAIL_HOST_USER=your-email@gmail.com
EMAIL_HOST_PASSWORD=your-app-password
DEFAULT_FROM_EMAIL=noreply@landarsfood.com

# AWS S3 Configuration (Optional)
AWS_ACCESS_KEY_ID=your_aws_access_key
AWS_SECRET_ACCESS_KEY=your_aws_secret_key
AWS_STORAGE_BUCKET_NAME=your-bucket-name
AWS_S3_REGION_NAME=us-east-1

# Business Information
BUSINESS_NAME=Landars Food
BUSINESS_ADDRESS=Your Business Address
BUSINESS_CITY=Your City
BUSINESS_COUNTRY=Your Country
BUSINESS_POSTAL_CODE=Your Postal Code
```

### Generate Secret Key

```bash
docker compose run --rm --no-deps backend python generate_secret_key.py
```

The frontend's `NEXT_PUBLIC_*` values (and `URL_BASE`, `STRIPE_PUBLISHABLE_KEY`) are baked in at build time. For
production builds they come from GitHub repository variables and must equal the server's `.env`; see
[`docs/CICD_RUNBOOK.md`](docs/CICD_RUNBOOK.md) §4.2.

## 🎮 Usage

### Access points (local `docker compose`)

- **Site** (through nginx): https://localhost (nginx generates a throwaway `localhost` certificate unless
  `nginx/certs/localhost.crt` / `.key` exist)
- **Django admin**: https://localhost/admin/
- **Backend directly**: http://127.0.0.1:8000 (published on loopback only)
- **Health**: https://localhost/health/ (Django), https://localhost/nginx-health (nginx)

The frontend container is not published on a host port; it is reached through nginx.

### Everyday commands

```bash
docker compose exec backend python manage.py shell
docker compose exec backend python manage.py makemigrations
docker compose exec backend python manage.py migrate
docker compose logs -f backend
```

`docker compose exec backend` runs the code baked into the image. After changing backend code, rebuild
(`docker compose up -d --build backend`) or mount the source into a one-off container (see [Testing](#testing)).

## 📚 API Documentation

URL prefixes, from `backend/backend/urls.py`:

| Prefix | App |
|---|---|
| `/api/auth/` | `account` — register, login, logout, token, user/profile, password change/reset, email verification, payment methods |
| `/api/` | `api` — products, categories, category groups, reviews, holiday events, wishlist, cart, orders |
| `/api/payments/` | payments (`api/payment_urls.py`) |
| `/api/shipping/` | `shipping` |
| `/api/festival/` | `festival` |
| `/pay/` | `billing` |
| `/admin/` | Django admin |
| `/health/` | liveness check |

See each app's `urls.py` for the exact routes and methods.

## 🔒 Security Features

### Authentication Security

- **JWT Tokens**: Secure token-based authentication with rotation
- **Email Verification**: Required email verification for new accounts
- **Password Reset**: Secure password reset with time-limited tokens
- **Account Lockout**: Automatic lockout after failed login attempts
- **Rate Limiting**: API rate limiting to prevent abuse

### Data Protection

- **Encrypted Storage**: Sensitive data encrypted at rest
- **Secure Headers**: Security headers for XSS and CSRF protection
- **Input Validation**: Comprehensive input validation and sanitization
- **SQL Injection Prevention**: Parameterized queries and ORM usage

### Monitoring & Auditing

- **Security Logging**: Comprehensive audit trail of all actions
- **Failed Login Tracking**: Monitoring and alerting for suspicious activity
- **Token Management**: Automatic cleanup of expired tokens
- **Performance Monitoring**: Database and application performance tracking

### Production bot and abuse prevention

- **Nginx**: POST to `/` returns 405; root path is rate-limited to throttle crawlers and scanners.
- **Cloudflare** (recommended): WAF rule to block POST `/`, Bot Fight Mode, and optional rate limiting.
- **Postgres**: published on `127.0.0.1` only; `pg_hba` can be hardened with zero downtime by the
  **Harden Postgres** workflow. Remote access is through an SSH tunnel (`management/db_tunnel.sh`). See
  [`docs/CICD_RUNBOOK.md`](docs/CICD_RUNBOOK.md) §10.

## 💾 Backup & Recovery

There are two independent backup paths:

- **Every release** takes a `pg_dump -Fc`, verifies it, and keeps the last 7 in `<project>/.cd-state/backups/` on
  the server. These stay on the server.
- **`management/pg_backup.sh`** — manual/scheduled SQL dumps, PITR base backups and WAL archiving, with upload to S3
  when AWS credentials are configured. Full guide: [docs/PG_BACKUP.md](docs/PG_BACKUP.md).

```bash
./management/pg_backup.sh backup          # SQL dump
./management/pg_backup.sh full-backup     # SQL dump + PITR base backup
./management/pg_backup.sh stats           # backup statistics
./management/pg_backup.sh pitr-status     # WAL archiving status
./management/pg_backup.sh help            # all commands
```

### Restore

Restores are manual; nothing in CI restores a database.

```bash
# Into <db>_restore, leaving the live database alone (default)
./management/pg_backup.sh restore <backup_file>

# Restore, validate and swap into live (keeps the old database)
./management/pg_backup.sh restore <backup_file> --promote

# Point-in-time recovery
./management/pg_backup.sh pitr-restore --target-time '2025-12-17 15:30:00'
```

A restore restarts the compose `backend` service; on a server that runs blue/green, restart the live slot
afterwards: `docker restart landars-backend-<slot>` (`.cd/deploy.sh status` shows the slot).

### S3

With these in `.env` (and the AWS CLI on the server), `pg_backup.sh` uploads to
`s3://$AWS_STORAGE_BUCKET_NAME/db_backups/…`:

```bash
AWS_ACCESS_KEY_ID=your_access_key
AWS_SECRET_ACCESS_KEY=your_secret_key
AWS_STORAGE_BUCKET_NAME=your-backup-bucket
AWS_S3_REGION_NAME=us-east-1
```

To restore from S3, copy the dump down with `aws s3 cp` and pass its path to `pg_backup.sh restore`.

## 🚀 Deployment & CI/CD

Work lands on `dev`; `main` is production. Every push to `main` is tested, built and released **without downtime**
by GitHub Actions. The database and other data are never restarted, recreated or deleted by a release.

```
push to main ─► CI: backend tests · frontend lint/types/tests/build · nginx -t · deploy-script safety lint
              ─► images pushed to Docker Hub tagged with the commit SHA
              ─► deploy/deploy.sh on the server (blue/green):
                   check server + data ► pg_dump ► start the new version next to the old one ►
                   migrations (breaking ones are refused) ► smoke tests ► nginx reload ►
                   swap Celery ► remove the old version        (any failure keeps/restores the old one)
```

| Workflow | Runs on | Does |
|---|---|---|
| `ci.yml` | every pull request; called by `deploy.yml` | tests + image builds (pushes images only when called for a release) |
| `deploy.yml` | push to `main`; manual run | release. Manual inputs: `sha` (empty = tip of `main`, an older SHA = **roll back** to that already-built commit), `bootstrap`, `allow_breaking_migrations`, `skip_tests` |
| `deploy-rehearsal.yml` | PRs touching `deploy/**`, `nginx/**`, `docker-compose.yml`; manual | full bootstrap/release/failure rehearsal on a scratch stack on the runner |
| `server-preflight.yml` | manual | read-only audit of the server |
| `harden-postgres.yml` | manual (`status` / `apply` / `revert`) | closes Postgres to password guessing from the internet, zero downtime |

A push to `main` touches the server only when the repository variable `DEPLOY_ENABLED` is `true`; a manual run
always deploys. Rollback restores code only; migrations are forward-only, so they must stay backward compatible
for one release (the release refuses ones that are not, unless `allow_breaking_migrations` is ticked).

Locally:

```bash
deploy/tests/lint.sh          # safety lint (CI runs it too)
deploy/tests/run-local.sh     # the rehearsal on Docker Desktop
```

On the server, `<PROJECT_PATH>/.cd/deploy.sh` offers `status`, `preflight`, `logs <service>` and `manage <args>`.

**Setup, secrets, variables and day-to-day operations: [`docs/CICD_RUNBOOK.md`](docs/CICD_RUNBOOK.md).**

### Versions

- Node 24 (`setup-node` `node-version: 24`, `node:24-alpine`, `@types/node` `^24`); Python 3.12 (`python:3.12-alpine`).
- GitHub Actions are pinned by commit SHA (`actions/checkout` v7, `actions/setup-node` v7, `docker/login-action` v4,
  `docker/setup-buildx-action` v4, `docker/build-push-action` v7). Dependabot opens one grouped PR for them
  against `dev` every week.

### TLS certificates

nginx reads certificates from `nginx/certs/` (mounted read-only at `/etc/ssl/landarsfood`): `landarsfood.com.pem`,
`landarsfood.com.key.pem` and `cloudflare.crt`; optionally `localhost.crt` / `localhost.key` for local HTTPS. The
directory is not in git.

## 🛠️ Development

### Branches

Branch from `dev`, open pull requests into `dev`. Merging `dev` into `main` releases to production.

### Backend

The backend runs in Docker; there is no host virtualenv. `docker compose exec backend` uses the image's baked
code, so to run your working copy, mount it into a one-off container:

```bash
docker compose run --rm -T -v "$PWD/backend:/backend" backend python manage.py check
docker compose run --rm -T -v "$PWD/backend:/backend" backend python manage.py makemigrations
```

### Frontend

```bash
cd frontend-marketplace
npm ci
npm run dev          # next dev --turbopack
npm run lint
npx tsc --noEmit
npm run build
```

Point it at a backend with `NEXT_PUBLIC_API_BASE_URL` (for example `http://127.0.0.1:8000`).

### Database management

```bash
management/db_tunnel.sh user@server                   # SSH tunnel to the server's Postgres (127.0.0.1:15432)
docker compose exec backend python manage.py review_similar_users --dry-run   # find duplicate users locally
# on the server: .cd/deploy.sh manage review_similar_users   (interactive merge in the live slot)
docker compose exec postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

## 🧪 Testing

### Backend

CI runs `.github/ci/run-backend-tests.sh` against the built image: `manage.py check`,
`makemigrations --check`, then the suite. Default discovery skips `api` (no `__init__.py`) and `reconciliation`,
so they are passed as explicit labels. Known pre-existing failures are listed in
`.github/ci/known-backend-failures.txt`; CI fails only on failures not in that list.

The same gate locally, against a freshly built image:

```bash
docker build -t landars-ci/backend:test backend
.github/ci/run-backend-tests.sh landars-ci/backend:test
```

Or with your working copy against the compose database:

```bash
docker compose run --rm -T -v "$PWD/backend:/backend" backend \
  python manage.py test . reconciliation $(cd backend/api && ls test*.py | sed 's/\.py$//; s/^/api./') --noinput
```

Run one test command at a time: every run uses the same test database and drops it at start.

### Frontend

```bash
cd frontend-marketplace
npm test             # jest
npm run test:e2e     # Playwright
```

## 📊 Monitoring & Logging

Locally:

```bash
docker compose logs -f backend
docker compose logs frontend-marketplace
docker compose exec postgres pg_isready
```

On the server the application runs as blue/green containers (`landars-backend-<slot>`, …), not compose services:

```bash
cd <PROJECT_PATH>
.cd/deploy.sh status
.cd/deploy.sh logs backend -f --tail 100   # backend | frontend | celery | celery-email | celery-beat | nginx
tail -50 .cd-state/runs/$(cat .cd-state/runs/LATEST).log
```

## 🤝 Contributing

1. Branch from `dev`: `git checkout -b feature/your-feature-name dev`
2. Make your changes; run the backend and frontend tests (see [Testing](#testing)).
3. Open a pull request into `dev`. CI must pass; PRs that touch `deploy/`, `nginx/` or `docker-compose.yml` also
   run the Deploy rehearsal.

### Code standards

- **Python**: PEP 8; a model change needs its migration (CI runs `makemigrations --check`)
- **Migrations**: backward compatible for one release (no column/table removal or rename in the same release as
  the code change); see the runbook §3
- **TypeScript**: ESLint (`npm run lint`) and `tsc --noEmit` must pass

## 📄 License

The repository does not contain a LICENSE file.

## 🆘 Support

### Getting Help

1. **Check the documentation** in this README
2. **Review existing issues** on GitHub
3. **Create a new issue** with detailed information
4. **Contact support** at support@landarsfood.com

### Troubleshooting

#### Common Issues

**Database Connection Issues:**

```bash
# Check database status
docker compose exec postgres pg_isready
```

On the production server do not restart postgres or run `docker compose down`/`up` in the project root; see the
runbook §8.

**Frontend build issues (local):**

```bash
cd frontend-marketplace
rm -rf node_modules .next
npm ci
```

**A release failed:** see the troubleshooting table in [`docs/CICD_RUNBOOK.md`](docs/CICD_RUNBOOK.md) §7.

#### Log Analysis

```bash
# Check application logs (local)
docker compose logs backend | grep ERROR
docker compose logs frontend-marketplace | grep ERROR

# Check database logs
docker compose logs postgres | grep ERROR
```

### Performance Optimization

- **Database Indexing**: Optimized queries with proper indexes
- **Caching**: Redis integration for improved performance
- **CDN**: Static file delivery optimization
- **Load Balancing**: Horizontal scaling capabilities

---

## 🎉 Acknowledgments

- **Django Community** for the excellent framework
- **Next.js Team** for the amazing React framework
- **PostgreSQL Community** for the robust database system
- **Docker Team** for containerization technology
- **All Contributors** who have helped improve this project

---

**Built with ❤️ by the Landars Food Team**

For more information, visit our [website](https://landarsfood.com) or contact us at [info@landarsfood.com](mailto:info@landarsfood.com).
