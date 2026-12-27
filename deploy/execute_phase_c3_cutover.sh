#!/usr/bin/env bash
# ==============================================================================
# school-erp-saas — Phase C3 Live Staging Execution & Pilot Cutover Orchestrator
# ==============================================================================
# Orchestrates all three Phase C3 verification & cutover stages for the
# two-school pilot (`future-academy-ye` 2026-2027 530.00 YER/USD +
# `sanaa-public-01` PUBLIC / Hybrid Edge) and captures timestamped JSON logs.
#
# Modes:
#   --mode preflight  Runs all checks verifiable without Docker/Postgres/S3 and
#                     explicitly flags live staging-host prerequisites as waivers
#                     (never fabricates a live PASS).
#   --mode live       Enforces 100% live staging-host execution (zero skips):
#                     Docker Compose prod+edge, Next.js build, Alembic heads,
#                     real `.dump.enc` AES-256 staging restore drill + S3/R2
#                     mirror check, and live read-only post-cutover audit.
#
# Usage:
#   bash deploy/execute_phase_c3_cutover.sh --mode preflight
#   BACKUP_ENCRYPTION_PASSPHRASE=... \
#     bash deploy/execute_phase_c3_cutover.sh --mode live \
#       --enc-file /var/backups/school-erp/daily/tenant_future_academy_ye.dump.enc \
#       --target-db tenant_restore_drill_stage \
#       --source-students 420 --source-invoices 840 --source-journal-lines 2520
# ==============================================================================
set -euo pipefail

MODE="preflight"
ENC_FILE=""
TARGET_DB="tenant_restore_drill_stage"
SOURCE_STUDENTS="0"
SOURCE_INVOICES="0"
SOURCE_JOURNAL_LINES="0"
EVIDENCE_DIR=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --mode)
      MODE="${2:-}"
      shift 2
      ;;
    --enc-file)
      ENC_FILE="${2:-}"
      shift 2
      ;;
    --target-db)
      TARGET_DB="${2:-}"
      shift 2
      ;;
    --source-students)
      SOURCE_STUDENTS="${2:-0}"
      shift 2
      ;;
    --source-invoices)
      SOURCE_INVOICES="${2:-0}"
      shift 2
      ;;
    --source-journal-lines)
      SOURCE_JOURNAL_LINES="${2:-0}"
      shift 2
      ;;
    --evidence-dir)
      EVIDENCE_DIR="${2:-}"
      shift 2
      ;;
    -h|--help)
      echo "Usage: bash deploy/execute_phase_c3_cutover.sh --mode <preflight|live> [options]"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

if [[ "${MODE}" != "preflight" && "${MODE}" != "live" ]]; then
  echo "Invalid --mode '${MODE}'. Expected 'preflight' or 'live'." >&2
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

if [[ -z "${EVIDENCE_DIR}" ]]; then
  EVIDENCE_DIR="/tmp/school_erp_c3_evidence_${STAMP}"
fi
mkdir -p "${EVIDENCE_DIR}"
chmod 700 "${EVIDENCE_DIR}"

cd "${REPO_ROOT}"

echo "========================================================================"
echo " school-erp-saas — Phase C3 Cutover Execution (${MODE})"
echo " Timestamp (UTC) : ${STAMP}"
echo " Evidence Dir    : ${EVIDENCE_DIR}"
echo " Pilot Cohort    : future-academy-ye (530.00 YER/USD) + sanaa-public-01"
echo "========================================================================"

# ------------------------------------------------------------------------------
# Stage 1: Release Gate & Smoke Runner (deploy/verify_release_gates.sh)
# ------------------------------------------------------------------------------
echo ""
echo "[STAGE 1/3] Executing Release Gates..."
if [[ "${MODE}" == "preflight" ]]; then
  SKIP_FRONTEND_BUILD=true SKIP_DOCKER_CONFIG=true \
    bash "${REPO_ROOT}/deploy/verify_release_gates.sh" \
    | tee "${EVIDENCE_DIR}/stage1_release_gates.log"
else
  # Live mode requires zero skipped gates and real production env hygiene
  if [[ -f "${REPO_ROOT}/backend/.env" ]]; then
    python3 - <<'PY'
from pathlib import Path
import sys
sys.path.insert(0, "backend")
from app.core.tenancy import validate_production_secrets

env_map = {}
for raw_line in Path("backend/.env").read_text(encoding="utf-8").splitlines():
    line = raw_line.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    k, v = line.split("=", 1)
    env_map[k.strip()] = v.strip().strip('"').strip("'")

validate_production_secrets(env_map)
print("[PASS] backend/.env passed fail-fast production secret & flag validation")
PY
  else
    echo "[FAIL] backend/.env is required for --mode live." >&2
    exit 1
  fi
  bash "${REPO_ROOT}/deploy/verify_release_gates.sh" \
    | tee "${EVIDENCE_DIR}/stage1_release_gates.log"
fi

# ------------------------------------------------------------------------------
# Stage 2: Encrypted Restore Drill & S3/R2 Mirror Verification
# ------------------------------------------------------------------------------
echo ""
echo "[STAGE 2/3] Executing Encrypted Restore & S3/R2 Mirror Drill..."
if [[ "${MODE}" == "preflight" ]]; then
  python3 "${REPO_ROOT}/backend/scripts/verify_restore_drill.py" \
    --dry-run --tenant future-academy-ye --json \
    > "${EVIDENCE_DIR}/stage2_restore_drill.json"
  echo "[PASS] Preflight AES-256 + SHA-256 restore drill round-trip recorded -> ${EVIDENCE_DIR}/stage2_restore_drill.json"
else
  if [[ -z "${ENC_FILE}" ]]; then
    echo "[FAIL] --enc-file <path-to-.dump.enc> is required in --mode live." >&2
    exit 1
  fi
  if [[ -z "${BACKUP_ENCRYPTION_PASSPHRASE:-}" ]]; then
    echo "[FAIL] BACKUP_ENCRYPTION_PASSPHRASE env var must be set in --mode live." >&2
    exit 1
  fi
  python3 "${REPO_ROOT}/backend/scripts/verify_restore_drill.py" \
    --tenant future-academy-ye \
    --enc-file "${ENC_FILE}" \
    --target-db "${TARGET_DB}" \
    --source-students "${SOURCE_STUDENTS}" \
    --source-invoices "${SOURCE_INVOICES}" \
    --source-journal-lines "${SOURCE_JOURNAL_LINES}" \
    --check-offsite-sync \
    --json \
    > "${EVIDENCE_DIR}/stage2_restore_drill.json"
  echo "[PASS] Live staging encrypted restore drill & S3/R2 mirror check passed -> ${EVIDENCE_DIR}/stage2_restore_drill.json"
fi

# ------------------------------------------------------------------------------
# Stage 3: Read-Only Post-Cutover Audit & 72-Hour Pilot Monitoring Baseline
# ------------------------------------------------------------------------------
echo ""
echo "[STAGE 3/3] Executing Read-Only Post-Cutover Audit..."
if [[ "${MODE}" == "preflight" ]]; then
  python3 "${REPO_ROOT}/backend/scripts/post_cutover_audit.py" \
    --dry-run --max-edge-lag-minutes 15 --max-dead-letters 0 --max-p95-latency-ms 200 --json \
    > "${EVIDENCE_DIR}/stage3_post_cutover_audit.json"
  echo "[PASS] Preflight read-only post-cutover audit recorded -> ${EVIDENCE_DIR}/stage3_post_cutover_audit.json"
else
  python3 "${REPO_ROOT}/backend/scripts/post_cutover_audit.py" \
    --max-edge-lag-minutes 15 --max-dead-letters 0 --max-p95-latency-ms 200 --json \
    > "${EVIDENCE_DIR}/stage3_post_cutover_audit.json"
  echo "[PASS] Live read-only post-cutover audit passed (RB-01..RB-04 clear) -> ${EVIDENCE_DIR}/stage3_post_cutover_audit.json"
fi

echo ""
echo "========================================================================"
if [[ "${MODE}" == "preflight" ]]; then
  echo " PHASE C3 PREFLIGHT COMPLETE (Staging-host live waivers remain open;"
  echo " re-run with --mode live on the Staging VPS before DNS cutover)."
else
  echo " PHASE C3 LIVE STAGING & CUTOVER VERIFICATION PASSED (ALL GATES GREEN)."
fi
echo " Evidence saved in: ${EVIDENCE_DIR}"
echo "========================================================================"
