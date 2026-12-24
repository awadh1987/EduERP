# Advanced Platform Architecture: Custom Domains, External DB Hosts, Omnichannel Communications, Super Admin Control Plane & Per-School CMS

## 1. Custom Domains + External Dedicated DB Servers
To support both standard SaaS schools (`{slug}.erpdomain.com` on shared PostgreSQL clusters) and enterprise, university, or government institutions (`erp.schoolname.edu.ye` on dedicated external PostgreSQL servers):
- **Domain Resolution (`tenancy_v2.py`):**
  1. Checks `X-Tenant-Slug` header first (for mobile apps and internal API calls).
  2. Checks if `Host` / `X-Forwarded-Host` is a subdomain of `BASE_DOMAIN` (`{slug}.erpdomain.com`).
  3. Otherwise performs a Redis-cached lookup against `erp_control_plane.tenants.custom_domain`.
- **On-Demand SSL for Custom Domains:**
  - Uses Nginx ACME HTTP-01 challenge (`/.well-known/acme-challenge/`) or Caddy on-demand TLS backed by an internal `/control/v1/domains/verify` endpoint so any school pointing a `CNAME` to `cname.erpdomain.com` gets automatic HTTPS without manual SSH edits.
- **External DB Server Onboarding (`db_provisioning_mode`):**
  - `MANAGED_CLUSTER`: Platform creates the isolated PostgreSQL role and database automatically on your SaaS PostgreSQL cluster behind PgBouncer.
  - `EXTERNAL_DEDICATED`: Enterprise school or Ministry provides their own external PostgreSQL server (`host`, `port`, `db_name`, `db_user`, `password`, `ssl_mode='require'`). The platform tests connectivity and `CREATE` privileges, encrypts credentials with AES-256 (Fernet), runs Alembic tenant migrations remotely, and routes traffic directly to their server.

---

## 2. Client-First Omnichannel Communications (WhatsApp, SMS, Email, Push)
Designed around **Client-First Template & Provider Ownership**:
1. **Per-School Provider Credentials (Encrypted in Tenant DB):**
   - Each school configures its own **WhatsApp Business Cloud API / Evolution API / Twilio**, **Local SMS Gateway (e.g., Yemen Mobile, Sabafon, MTN, or custom HTTP SMS aggregators)**, **SMTP Email**, and **Firebase FCM** credentials—with optional fallback to the SaaS Platform's shared gateway (billed via SMS/WhatsApp wallet credits).
2. **Bilingual Template Engine (`communication_templates`):**
   - Pre-seeded Arabic & English templates with variable placeholders (`{{student_name}}`, `{{amount}}`, `{{due_date}}`, `{{receipt_no}}`, `{{attendance_status}}`).
   - School admins customize templates directly from the UI without developer intervention.
3. **Offline-Safe Outbox Queue (`notification_outbox`):**
   - If internet drops or a local SMS modem is temporarily busy, messages stay queued in PostgreSQL with exponential backoff retry and delivery status tracking (`QUEUED -> SENT -> DELIVERED -> FAILED`).

---

## 3. Platform Super Admin Control Plane (`/super-admin`)
A dedicated **SaaS Owner Command Center** backed by `erp_control_plane`:
- **Tenant Lifecycle & Health:** Provision schools (Private or Public), suspend/reactivate non-paying tenants, migrate a school from shared DB to an external dedicated DB, and monitor Alembic schema versions across all schools.
- **Global User & SSO Directory:** Search any user across all schools, reset locked School Super Admin passwords, or issue short-lived **Support Impersonation Tokens** (recorded in `platform_audit_logs`) to troubleshoot a school's issue safely.
- **Subscription Plans, Feature Flags & Usage Quotas:** Control `max_students`, `max_campuses`, `custom_domain_allowed`, `hide_platform_branding`, `external_db_allowed`, `storage_quota_mb`, and SMS credit balances per school.
- **Public School Ministry / District Hierarchy:** Group public schools under regional directorates/ministries for read-only compliance roll-up dashboards.

---

## 4. Per-School Standalone Landing Page (CMS) & Media Control Plane
Every school gets a **public-facing website** at `https://{slug}.erpdomain.com/` (or `https://erp.schoolname.edu.ye/`) before the `/login` route:
- **Section-Based Public CMS (`school_landing_pages`):** Hero banner, Principal's welcome message (AR/EN), Academic Programs/Stages, Photo Gallery, News/Events, Admissions CTA button (linked directly to `/apply`), and Contact/Map section.
- **Per-School Media Control Plane (`media_assets`):**
  - Centralized file manager per school with storage quota enforcement (e.g., 5 GB on Basic, 50 GB on Enterprise).
  - Supports **S3 / Cloudflare R2 / MinIO** in the cloud and seamless local filesystem storage on **Campus Edge Offline Nodes**.
  - Tracks MIME type, file size, SHA-256 checksum, folder tags (`branding`, `admissions`, `lms`, `receipts`, `cms`), and prevents orphaned media bloat.

---

## 5. Best-in-Class Production Safeguards (Recommended & Built-In)
To make this School ERP Platform commercially bulletproof and enterprise-ready:
1. **Immutable Financial & Grade Audit Trail (`audit_logs`):** Database trigger / service middleware recording `actor_user_id`, `action`, `ip_address`, `old_values_json`, and `new_values_json` for every invoice edit, receipt void, grade change, and attendance override.
2. **Academic Year Rollover Wizard:** One-click year-end batch processor that promotes passing students to the next grade, retains failing students, archives graduated seniors, carries forward unpaid fee balances as opening receivables, and initializes the new academic year's sections.
3. **Maker-Checker (Dual Approval) Controls:** Configurable approval thresholds for sensitive actions (e.g., fee discounts > 20%, receipt cancellations, payroll runs, and final report card publishing).
4. **Automated Per-Tenant Encrypted Backups (`pg_dump` -> S3/R2):** Nightly background worker iterating over `erp_control_plane.tenants`, dumping each isolated DB (`pg_dump -Fc`), encrypting with AES-256/GPG, uploading to off-site object storage, and verifying restore integrity.
