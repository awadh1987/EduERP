#!/usr/bin/env bash
# ==============================================================================
# school-erp-saas — Phase C3 / E6 Pre-Release Cutover Gate & Verification Script
# ==============================================================================
# Production Target: edu-ye.online (Primary VPS IPv4: 199.247.0.53)
# Runs all mandatory P0/P1/E1-E6 release gates before pilot/production cutover:
#   1. Backend unit/contract/hardening tests (E1–E6 via unittest + pytest)
#      and Frontend TypeScript logic tests (`npx tsx --test src/utils/*.test.ts`)
#   2. Single-head Alembic verification for control plane (`0002_external_db_and_domains`)
#      and tenant plane (`0001`..`0011_ai_copilot_suite` or latest single head)
#   3. Next.js App Router typegen, TypeScript typecheck & production build
#      + strict `src/` vs. `frontend/src/` zero cross-import check
#   4. Docker Compose config validation (Cloud Prod & Hybrid Campus Edge)
#   5. Security, `edu-ye.online` / `199.247.0.53` domain baseline, and offline
#      standalone client (`mobile_app/` + `desktop_app/`) artifact validation
#
# Usage:
#   bash deploy/verify_release_gates.sh
#
# Optional env flags:
#   SKIP_FRONTEND_BUILD=true   Skip Next.js build when running backend-only CI
#   SKIP_DOCKER_CONFIG=true    Skip docker compose config when Docker is absent
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
TARGET_BASE_DOMAIN="${BASE_DOMAIN:-edu-ye.online}"
TARGET_VPS_IP="${PRODUCTION_VPS_IP:-199.247.0.53}"

PASS_COUNT=0
FAIL_COUNT=0

log_step() {
  printf '\n\033[1;34m==> [GATE] %s\033[0m\n' "$1"
}

log_ok() {
  PASS_COUNT=$((PASS_COUNT + 1))
  printf '\033[0;32m[PASS]\033[0m %s\n' "$1"
}

log_fail() {
  FAIL_COUNT=$((FAIL_COUNT + 1))
  printf '\033[0;31m[FAIL]\033[0m %s\n' "$1" >&2
}

cd "${REPO_ROOT}"

# ------------------------------------------------------------------------------
# Gate 1: Backend Test Suite (E1–E6 unittest + pytest) & Frontend TS Tests
# ------------------------------------------------------------------------------
log_step "1/5 Running backend tests (unittest / pytest) and frontend TypeScript tests"
python3 -m unittest discover -s backend/tests -v
log_ok "python3 unittest backend suite (Phases A2–E6) passed"

if command -v pytest >/dev/null 2>&1; then
  pytest backend/tests/test_release_contracts.py backend/tests/test_edge_sync_chaos.py -v
  pytest backend/tests/test_phase_e6_offline_clients_and_cutover.py -v
  log_ok "pytest contract, edge-sync chaos & E6 offline suites passed"
else
  printf '[INFO] pytest not installed in PATH; full backend suite already verified via python3 unittest.\n'
fi

if command -v npx >/dev/null 2>&1; then
  npx --yes tsx --test src/utils/*.test.ts
  log_ok "frontend TypeScript unit test suite (tsx --test) passed"
else
  log_fail "npx is not installed in PATH."
  exit 1
fi

# ------------------------------------------------------------------------------
# Gate 2: Alembic Single-Head Verification (Control Plane & Tenant Plane)
# ------------------------------------------------------------------------------
log_step "2/5 Validating single-head Alembic revisions (control: 0002, tenant: 0011+)"
if command -v alembic >/dev/null 2>&1; then
  CONTROL_HEADS="$(alembic -c backend/alembic_control.ini heads)"
  CONTROL_HEAD_COUNT="$(printf '%s\n' "${CONTROL_HEADS}" | grep -c '(head)' || true)"
  printf '%s\n' "${CONTROL_HEADS}"
  if [[ "${CONTROL_HEAD_COUNT}" -ne 1 ]]; then
    log_fail "Expected exactly 1 control-plane Alembic head, found ${CONTROL_HEAD_COUNT}."
    exit 1
  fi
  printf '%s\n' "${CONTROL_HEADS}" | grep -q '0002_external_db_and_domains' \
    || { log_fail "Control-plane Alembic head must include 0002_external_db_and_domains"; exit 1; }
  log_ok "Control-plane Alembic has exactly 1 head (0002_external_db_and_domains)"

  TENANT_HEADS="$(alembic -c backend/alembic_tenant.ini heads)"
  TENANT_HEAD_COUNT="$(printf '%s\n' "${TENANT_HEADS}" | grep -c '(head)' || true)"
  printf '%s\n' "${TENANT_HEADS}"
  if [[ "${TENANT_HEAD_COUNT}" -ne 1 ]]; then
    log_fail "Expected exactly 1 tenant Alembic head, found ${TENANT_HEAD_COUNT}."
    exit 1
  fi
  log_ok "Tenant Alembic has exactly 1 head"
else
  printf '[INFO] alembic CLI not in PATH; validating single-head revision DAG statically via Python AST...\n'
  python3 - <<'PY'
import ast
from pathlib import Path

def check_single_head(versions_dir: Path, required_prefixes: tuple[str, ...], expected_head: str | None = None) -> str:
    revs: dict[str, str | None] = {}
    for py_file in sorted(versions_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        rev = down = None
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name) and t.id == "revision":
                        rev = ast.literal_eval(node.value)
                    elif isinstance(t, ast.Name) and t.id == "down_revision":
                        down = ast.literal_eval(node.value)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                if node.target.id == "revision" and node.value is not None:
                    rev = ast.literal_eval(node.value)
                elif node.target.id == "down_revision" and node.value is not None:
                    down = ast.literal_eval(node.value)
        if rev:
            revs[str(rev)] = str(down) if down is not None else None
    referenced = {d for d in revs.values() if d is not None}
    heads = [r for r in revs if r not in referenced]
    assert len(heads) == 1, f"{versions_dir}: expected 1 head, found {heads}"
    for prefix in required_prefixes:
        assert any(r.startswith(prefix) for r in revs), f"{versions_dir}: missing revision {prefix}*"
    if expected_head:
        assert heads[0] == expected_head or heads[0] > expected_head, (
            f"{versions_dir}: expected head >= {expected_head}, found {heads[0]}"
        )
    print(f"  {versions_dir}: linear DAG verified ({len(revs)} revisions), single head = {heads[0]}")
    return heads[0]

check_single_head(
    Path("backend/alembic_control/versions"),
    ("0001", "0002"),
    expected_head="0002_external_db_and_domains",
)
check_single_head(
    Path("backend/alembic_tenant/versions"),
    ("0001", "0003", "0004", "0005", "0006", "0007", "0008", "0009", "0010", "0011"),
    expected_head="0011_ai_copilot_suite",
)
PY
  log_ok "Control-plane (0002_external_db_and_domains) & Tenant (0001->0011_ai_copilot_suite) single-head DAG verified"
fi

# ------------------------------------------------------------------------------
# Gate 3: Next.js App Router Typegen, TypeScript Check, Build & Separation Audit
# ------------------------------------------------------------------------------
log_step "3/5 Verifying src/ vs. frontend/ separation and Next.js production build"
if grep -rn '\.\./\.\./src' "${REPO_ROOT}/frontend/src" >/dev/null 2>&1; then
  log_fail "Cross-import detected from root src/ into frontend/src/."
  exit 1
fi
log_ok "Strict src/ vs. frontend/src/ separation verified (0 cross-imports)"

if [[ "${SKIP_FRONTEND_BUILD:-false}" == "true" ]]; then
  printf '[SKIP] SKIP_FRONTEND_BUILD=true set.\n'
else
  (
    cd "${REPO_ROOT}/frontend"
    npx next typegen && npx tsc --noEmit && npm run build
  )
  log_ok "Next.js typegen, tsc --noEmit, and production build succeeded"
fi

# ------------------------------------------------------------------------------
# Gate 4: Docker Compose Config Validation (Cloud Prod & Hybrid Edge)
# ------------------------------------------------------------------------------
log_step "4/5 Validating Docker Compose syntax (prod & edge for ${TARGET_BASE_DOMAIN})"
if [[ "${SKIP_DOCKER_CONFIG:-false}" == "true" ]]; then
  printf '[SKIP] SKIP_DOCKER_CONFIG=true set.\n'
else
  if ! command -v docker >/dev/null 2>&1; then
    log_fail "docker CLI not found in PATH."
    exit 1
  fi

  TMP_ENV_FILE=""
  ENV_FILE="${REPO_ROOT}/backend/.env"
  if [[ ! -f "${ENV_FILE}" ]]; then
    # Generate an ephemeral placeholder env file solely for compose schema syntax validation
    TMP_ENV_FILE="$(mktemp)"
    trap '[[ -n "${TMP_ENV_FILE}" ]] && rm -f "${TMP_ENV_FILE}"' EXIT
    cat > "${TMP_ENV_FILE}" <<EOF
APP_ENV=production
ALLOW_DEMO_LOGIN=false
COOKIE_SECURE=true
POSTGRES_USER=erp_admin
POSTGRES_PASSWORD=placeholder_compose_syntax_only
PLATFORM_ADMIN_API_KEY=placeholder_compose_syntax_only
BASE_DOMAIN=${TARGET_BASE_DOMAIN}
PRODUCTION_VPS_IP=${TARGET_VPS_IP}
EDGE_DB_USER=edge_admin
EDGE_DB_PASSWORD=placeholder_compose_syntax_only
EDGE_DB_NAME=tenant_edge_local
EDGE_NODE_ID=campus-01-edge
EDGE_TENANT_SLUG=sanaa-public-01
CLOUD_SYNC_URL=https://sanaa-public-01.${TARGET_BASE_DOMAIN}/api/v1/sync/push
EDGE_SYNC_TOKEN=placeholder_compose_syntax_only
EDGE_LAN_DOMAIN=edge.school.local
EOF
    ENV_FILE="${TMP_ENV_FILE}"
  fi

  docker compose -f "${REPO_ROOT}/deploy/docker-compose.prod.yml" --env-file "${ENV_FILE}" config -q
  log_ok "deploy/docker-compose.prod.yml syntax valid"

  docker compose -f "${REPO_ROOT}/deploy/docker-compose.edge.yml" --env-file "${ENV_FILE}" config -q
  log_ok "deploy/docker-compose.edge.yml syntax valid"
fi

# ------------------------------------------------------------------------------
# Gate 5: Security, edu-ye.online Cutover & Offline Client Packaging Checks
# ------------------------------------------------------------------------------
log_step "5/5 Verifying P0–E6 security safeguards, edu-ye.online (${TARGET_VPS_IP}) & standalone client artifacts"
grep -qE '^USER[[:space:]]+appuser([[:space:]]|$)' "${REPO_ROOT}/backend/Dockerfile" \
  || { log_fail "backend/Dockerfile must run as non-root USER appuser"; exit 1; }
grep -q 'X-Content-Type-Options "nosniff"' "${REPO_ROOT}/deploy/nginx/default.conf" \
  || { log_fail "deploy/nginx/default.conf missing nosniff header"; exit 1; }
grep -q 'sandbox;' "${REPO_ROOT}/deploy/nginx/default.conf" \
  || { log_fail "deploy/nginx/default.conf missing /media/ sandbox CSP"; exit 1; }
grep -q 'return 403;' "${REPO_ROOT}/deploy/nginx/default.conf" \
  || { log_fail "deploy/nginx/default.conf missing /media/ script execution 403 block"; exit 1; }
grep -q 'edu-ye.online' "${REPO_ROOT}/deploy/nginx/default.conf" \
  || { log_fail "deploy/nginx/default.conf missing *.edu-ye.online server_name entry"; exit 1; }
grep -q 'verify_webhook_hmac_and_timestamp' "${REPO_ROOT}/backend/app/modules/finance/router.py" \
  || { log_fail "finance/router.py missing webhook HMAC + replay window verifier"; exit 1; }
grep -q 'trg_audit_logs_immutable' "${REPO_ROOT}/backend/alembic_tenant/versions/0001_init_tenant_schema.py" \
  || { log_fail "0001_init_tenant_schema.py missing audit_logs immutability trigger"; exit 1; }
grep -q 'validate_production_secrets()' "${REPO_ROOT}/backend/app/main.py" \
  || { log_fail "backend/app/main.py missing fail-fast validate_production_secrets() startup guard"; exit 1; }
grep -q '^APP_ENV=production$' "${REPO_ROOT}/backend/.env.example" \
  || { log_fail "backend/.env.example must default APP_ENV=production"; exit 1; }
grep -q '^ALLOW_DEMO_LOGIN=false$' "${REPO_ROOT}/backend/.env.example" \
  || { log_fail "backend/.env.example must default ALLOW_DEMO_LOGIN=false"; exit 1; }
! grep -qE '^CORS_ALLOWED_ORIGINS=.*\*' "${REPO_ROOT}/backend/.env.example" \
  || { log_fail "backend/.env.example must not allow wildcard CORS"; exit 1; }

# Standalone offline client packaging & flavor baseline checks (edu-ye.online)
for req_file in \
  "mobile_app/flavors/future_academy_ye.json" \
  "mobile_app/flavors/sanaa_public_01.json" \
  "mobile_app/scripts/build_android_release.sh" \
  "desktop_app/config/white_label_flavors.json" \
  "desktop_app/installer/school_erp_setup.iss" \
  "desktop_app/scripts/build_windows_exe.ps1" \
  "deploy/ci_build_standalone_clients.yml"
do
  [[ -f "${REPO_ROOT}/${req_file}" ]] || { log_fail "Missing E6 standalone client artifact: ${req_file}"; exit 1; }
done
grep -q '"edu-ye.online"' "${REPO_ROOT}/mobile_app/flavors/future_academy_ye.json" \
  || { log_fail "mobile_app future_academy_ye flavor must target edu-ye.online"; exit 1; }
grep -q '"edu-ye.online"' "${REPO_ROOT}/desktop_app/config/white_label_flavors.json" \
  || { log_fail "desktop_app white_label_flavors.json must target edu-ye.online"; exit 1; }

log_ok "All Phase A2–E6 security, edu-ye.online (${TARGET_VPS_IP}), and standalone offline client safeguards verified"

printf '\n\033[1;32mALL RELEASE GATES PASSED (%d checks passed, %d failed).\033[0m\n' "${PASS_COUNT}" "${FAIL_COUNT}"
