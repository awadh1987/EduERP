# Step-by-Step Build, GitHub, Antigravity IDE & SSH Release Workflow

This execution plan takes you from importing these Markdown specifications into **Google AI Studio**, pushing to **GitHub**, developing locally in **Antigravity IDE**, and deploying via **SSH** to your production Linux server.

---

## Step 1: Repository Structure to Generate in Google AI Studio

Feed `01_PRODUCT_REQUIREMENTS_PRD.md`, `02_SYSTEM_ARCHITECTURE.md`, `03_POSTGRESQL_DATABASE_SCHEMA.md`, and `04_API_AND_OFFLINE_SYNC_SPEC.md` into Google AI Studio and instruct it to scaffold the monorepo below:

```text
school-erp-platform/
├── docs/                                # Place these 5 .md specification files here
├── backend/
│   ├── app/
│   │   ├── main.py                      # FastAPI entrypoint + Tenant Router Middleware
│   │   ├── core/
│   │   │   ├── config.py                # Pydantic Settings (Control DB, Redis, Encryption keys)
│   │   │   ├── security.py              # JWT, Password hashing, AES-256 DSN encryption
│   │   │   └── tenancy.py               # Dynamic SQLAlchemy AsyncSession per School DB
│   │   ├── control_plane/               # Models & APIs for Tenant Provisioning & Subscriptions
│   │   ├── modules/
│   │   │   ├── sis/                     # Campuses, Admissions, Students, Guardians, Enrollments
│   │   │   ├── academics/               # Timetables, Exams, Report Cards (WeasyPrint RTL/LTR)
│   │   │   ├── lms/                     # Modular Homework, Quizzes, Materials
│   │   │   ├── attendance/              # Daily/Period/QR attendance + WhatsApp/SMS alerts
│   │   │   ├── finance/                 # Invoices, Cash/Bank/Gateway Receipts, Double-Entry GL
│   │   │   ├── hr/                      # Staff, Leaves, Payroll, Public School Civil-Service Export
│   │   │   ├── operations/              # Transport Routes, Library, Inventory
│   │   │   └── sync/                    # Outbox & Edge-to-Cloud Offline Sync Engine
│   │   └── i18n/                        # ar.json & en.json translation catalogs
│   ├── alembic_control/                 # Migrations for erp_control_plane
│   ├── alembic_tenant/                  # Migrations applied to every school's isolated DB
│   ├── manage.py                        # CLI: create-tenant, migrate-all-tenants, seed-demo
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/                            # Next.js (TypeScript + Tailwind RTL/LTR)
├── mobile/                              # Flutter Parent/Student/Teacher App (Offline SQLite)
├── deploy/
│   ├── docker-compose.prod.yml          # FastAPI, Celery, Redis, PostgreSQL, PgBouncer, Nginx
│   ├── docker-compose.edge.yml          # Lightweight Campus Local Offline Node
│   └── nginx/default.conf               # Wildcard subdomain routing (*.yourdomain.com)
└── .github/workflows/ci.yml             # Automated pytest + migration checks
```

---

## Step 2: Prompting Order Inside Google AI Studio
Build incrementally rather than asking for all files in one prompt:
1. **Prompt 1 (Core & Multi-DB Tenancy):** Generate `backend/app/core/*`, `control_plane/*`, `alembic_control/`, `alembic_tenant/`, and `manage.py` with isolated PostgreSQL DB provisioning.
2. **Prompt 2 (SIS, Public/Private Profiles & Academics):** Generate `modules/sis/*` and `modules/academics/*` including WeasyPrint bilingual Arabic/English report cards.
3. **Prompt 3 (Finance, General Ledger & Local Payments):** Generate `modules/finance/*` with automated double-entry journal posting for cash, bank transfer slip verification, and online gateways.
4. **Prompt 4 (Attendance, HR, Operations & Offline Sync):** Generate `modules/attendance/*`, `modules/hr/*`, `modules/operations/*`, and `modules/sync/*`.
5. **Prompt 5 (Frontend & Edge Docker):** Generate the Next.js RTL/LTR dashboard and `deploy/docker-compose.prod.yml`.

---

## Step 3: Push Code to GitHub
Once exported from Google AI Studio to your local machine:
```bash
git init
git add .
git commit -m "feat: initial School ERP SaaS architecture with isolated PostgreSQL per tenant"
git branch -M main
git remote add origin https://github.com/YOUR_ORG/school-erp-platform.git
git push -u origin main
```

---

## Step 4: Pull into Antigravity IDE & Local Verification
1. Open **Antigravity IDE** -> **Clone Repository** -> paste your GitHub repo URL.
2. Start local infrastructure (`postgres`, `pgbouncer`, `redis`) via Docker:
   ```bash
   docker compose -f deploy/docker-compose.prod.yml up -d postgres pgbouncer redis
   ```
3. Initialize the Control Plane DB and provision a test private school and test public school:
   ```bash
   cd backend
   alembic -c alembic_control.ini upgrade head
   python manage.py create-tenant --slug "alnoor-academy" --sector PRIVATE --type K12
   python manage.py create-tenant --slug "sanaa-public-01" --sector PUBLIC --type K12
   ```
4. Verify in PostgreSQL (`psql`) that `erp_control_plane`, `tenant_alnoor_academy`, and `tenant_sanaa_public_01` exist as completely separate databases.
5. Push refined commits from Antigravity IDE back to GitHub (`git push origin main`).

---

## Step 5: SSH Production Server Setup & Release

### 5.1 Server Prerequisites (Ubuntu 24.04 LTS Recommended)
Connect to your VPS/Dedicated Server via SSH:
```bash
ssh root@YOUR_SERVER_IP
```
Install Docker, Docker Compose, and Git:
```bash
apt update && apt upgrade -y
apt install -y git curl ufw
curl -fsSL https://get.docker.com | sh
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw enable
```

### 5.2 Deploy Application via SSH
```bash
mkdir -p /opt/school-erp && cd /opt/school-erp
git clone https://github.com/YOUR_ORG/school-erp-platform.git .
cp backend/.env.example backend/.env
# Edit backend/.env with strong PostgreSQL passwords, JWT secret, and AES-256 tenant encryption key
nano backend/.env

# Build and start all services
docker compose -f deploy/docker-compose.prod.yml up -d --build

# Run Control Plane migrations
docker compose -f deploy/docker-compose.prod.yml exec api alembic -c alembic_control.ini upgrade head
```

### 5.3 Wildcard DNS & SSL (For `*.yourdomain.com` School Subdomains)
1. In your DNS provider, add an **A Record** for `@` and `*` (wildcard) pointing to `YOUR_SERVER_IP`.
2. Obtain a wildcard Let's Encrypt SSL certificate using Certbot DNS challenge so every newly provisioned school subdomain automatically gets HTTPS.
3. Configure automated daily `pg_dump` backups for `erp_control_plane` and all `tenant_*` databases to off-site S3-compatible object storage.
