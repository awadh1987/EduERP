# Archived / Non-Authoritative Documentation Packs (`SCH-LOW-007`)

The following subdirectories under `docs/` are preserved for historical reference only and **must not** be copied into live code or migrations:

- **`docs/higher-ed-ibmi-pack/`** — Contains orphaned prototype files including a conflicting migration `0029_higher_ed_portal_and_stackable_credentials.py`. The authoritative migration chain lives strictly in `backend/alembic_tenant/versions/` (where `0029` is `0029_institution_program_level_types.py`, advancing cleanly through `0046_add_missing_fk_indexes.py`).
- **`docs/Tenant_Security_System/`** — Empty placeholder folder; authoritative tenancy and security docs live in the codebase (`backend/app/core/tenancy.py`, `security.py`) and audit reports.
- **`docs/accounting-audit/`** — Historical audit pack with overlapping numeric prefixes (`02–11`). Do not treat as active specification.
