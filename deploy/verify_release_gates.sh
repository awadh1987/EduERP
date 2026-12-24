#!/usr/bin/env bash
# ==============================================================================
# school-erp-saas — Final Pre-Release Gate & Smoke Verification Script
# ==============================================================================
# Runs all mandatory P0/P1 release gates before production cutover:
#   1. Backend release contract & edge-sync chaos test suites (pytest)
#   2. Alembic single-head verification (control plane & tenant schemas)
#   3. Next.js App Router typegen, TypeScript typecheck & production build
#   4. Docker Compose config validation (Cloud Prod & Hybrid Campus Edge)
#   5. Security baseline verification (non-root Dockerfile, /media/ CSP, webhooks)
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
# Gate 1: Backend Contract & Edge-Sync Chaos Tests
# ------------------------------------------------------------------------------
log_step "1/5 Running backend contract and edge-sync chaos tests"
if command -v pytest >/dev/null 2>&1; then
  pytest backend/tests/test_release_contracts.py backend/tests/test_edge_sync_chaos.py -v
  log_ok "pytest contract & edge-sync chaos suites passed"
else
  log_fail "pytest is not installed in PATH. Install backend/requirements.txt before release."
  exit 1
fi

# ------------------------------------------------------------------------------
# Gate 2: Alembic Single-Head Verification (Control Plane & Tenant Plane)
# ------------------------------------------------------------------------------
log_step "2/5 Validating Alembic migration heads (control & tenant)"
if ! command -v alembic >/dev/null 2>&1; then
  log_fail "alembic CLI is not installed in PATH."
  exit 1
fi

CONTROL_HEADS="$(alembic -c backend/alembic_control.ini heads)"
CONTROL_HEAD_COUNT="$(printf '%s\n' "${CONTROL_HEADS}" | grep -c '(head)' || true)"
printf '%s\n' "${CONTROL_HEADS}"
if [[ "${CONTROL_HEAD_COUNT}" -ne 1 ]]; then
  log_fail "Expected exactly 1 control-plane Alembic head, found ${CONTROL_HEAD_COUNT}."
  exit 1
fi
log_ok "Control-plane Alembic has exactly 1 head"

TENANT_HEADS="$(alembic -c backend/alembic_tenant.ini heads)"
TENANT_HEAD_COUNT="$(printf '%s\n' "${TENANT_HEADS}" | grep -c '(head)' || true)"
printf '%s\n' "${TENANT_HEADS}"
if [[ "${TENANT_HEAD_COUNT}" -ne 1 ]]; then
  log_fail "Expected exactly 1 tenant Alembic head, found ${TENANT_HEAD_COUNT}."
  exit 1
fi
log_ok "Tenant Alembic has exactly 1 head"

# ------------------------------------------------------------------------------
# Gate 3: Next.js App Router Typegen, TypeScript Check & Production Build
# ------------------------------------------------------------------------------
log_step "3/5 Verifying Next.js frontend typegen, tsc, and production build"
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
log_step "4/5 Validating Docker Compose syntax (prod & edge)"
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
    cat > "${TMP_ENV_FILE}" <<'EOF'
POSTGRES_USER=erp_admin
POSTGRES_PASSWORD=placeholder_compose_syntax_only
PLATFORM_ADMIN_API_KEY=placeholder_compose_syntax_only
BASE_DOMAIN=erpdomain.com
EDGE_DB_USER=edge_admin
EDGE_DB_PASSWORD=placeholder_compose_syntax_only
EDGE_DB_NAME=tenant_edge_local
EDGE_NODE_ID=campus-01-edge
EDGE_TENANT_SLUG=sanaa-public-01
CLOUD_SYNC_URL=https://sanaa-public-01.erpdomain.com/api/v1/sync/push
EDGE_SYNC_TOKEN=placeholder_compose_syntax_only
EDGE_LAN_DOMAIN=campus.local
EOF
    ENV_FILE="${TMP_ENV_FILE}"
  fi

  docker compose -f "${REPO_ROOT}/deploy/docker-compose.prod.yml" --env-file "${ENV_FILE}" config -q
  log_ok "deploy/docker-compose.prod.yml syntax valid"

  docker compose -f "${REPO_ROOT}/deploy/docker-compose.edge.yml" --env-file "${ENV_FILE}" config -q
  log_ok "deploy/docker-compose.edge.yml syntax valid"
fi

# ------------------------------------------------------------------------------
# Gate 5: Phase 7-9 Security & Hardening Invariant Checks
# ------------------------------------------------------------------------------
log_step "5/5 Verifying Phase 7-9 security safeguards"
grep -qE '^USER[[:space:]]+eduerp' "${REPO_ROOT}/backend/Dockerfile" \
  || { log_fail "backend/Dockerfile must run as non-root USER eduerp"; exit 1; }
grep -q 'X-Content-Type-Options "nosniff"' "${REPO_ROOT}/deploy/nginx/default.conf" \
  || { log_fail "deploy/nginx/default.conf missing nosniff header"; exit 1; }
grep -q 'sandbox;' "${REPO_ROOT}/deploy/nginx/default.conf" \
  || { log_fail "deploy/nginx/default.conf missing /media/ sandbox CSP"; exit 1; }
grep -q 'verify_webhook_hmac_and_timestamp' "${REPO_ROOT}/backend/app/modules/finance/router.py" \
  || { log_fail "finance/router.py missing webhook HMAC + replay window verifier"; exit 1; }
grep -q 'trg_audit_logs_immutable' "${REPO_ROOT}/backend/alembic_tenant/versions/0001_init_tenant_schema.py" \
  || { log_fail "0001_init_tenant_schema.py missing audit_logs immutability trigger"; exit 1; }
log_ok "All Phase 7-9 security safeguards verified"

printf '\n\033[1;32mALL RELEASE GATES PASSED (%d checks passed, %d failed).\033[0m\n' "${PASS_COUNT}" "${FAIL_COUNT}"
