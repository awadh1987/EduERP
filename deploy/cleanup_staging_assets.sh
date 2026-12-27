#!/usr/bin/env bash
# ==============================================================================
# Safe Pre-Staging Repository Asset Cleanup Script for school-erp-saas
# ------------------------------------------------------------------------------
# Removes duplicate hash-suffixed AI Studio reference uploads in
# `public/assets/aistudio/` and transient `.tempmediaStorage/` artifacts
# without touching production code (`backend/`, `frontend/`, `deploy/`, `docs/`).
#
# Usage:
#   bash deploy/cleanup_staging_assets.sh            # Dry-run (default, safe)
#   bash deploy/cleanup_staging_assets.sh --dry-run  # Explicit dry-run
#   bash deploy/cleanup_staging_assets.sh --apply    # Actually remove targets
# ==============================================================================
set -euo pipefail

APPLY=false
for arg in "$@"; do
  case "$arg" in
    --apply)
      APPLY=true
      ;;
    --dry-run)
      APPLY=false
      ;;
    -h|--help)
      echo "Usage: bash deploy/cleanup_staging_assets.sh [--dry-run | --apply]"
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      echo "Usage: bash deploy/cleanup_staging_assets.sh [--dry-run | --apply]" >&2
      exit 1
      ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
AISTUDIO_DIR="${REPO_ROOT}/public/assets/aistudio"
TEMP_MEDIA_DIR="${REPO_ROOT}/.tempmediaStorage"

echo "============================================================"
echo " school-erp-saas Pre-Staging Asset Cleanup"
echo " Mode: $([ "$APPLY" = true ] && echo 'APPLY (removing files)' || echo 'DRY-RUN (no files deleted)')"
echo " Repo: ${REPO_ROOT}"
echo "============================================================"

REMOVED_COUNT=0
CANDIDATE_COUNT=0

# 1. Identify duplicate/hash-suffixed reference uploads inside public/assets/aistudio/
#    Matches files containing `__<n>__<hex>` (e.g., `foo__1__62a2ef01.md`) or
#    trailing 8-char hex upload suffixes (`_<8-hex>.<ext>`).
if [ -d "${AISTUDIO_DIR}" ]; then
  echo ""
  echo "[1/2] Scanning ${AISTUDIO_DIR} for duplicate hash-suffixed uploads..."
  while IFS= read -r -d '' file_path; do
    rel_path="${file_path#"${REPO_ROOT}/"}"
    CANDIDATE_COUNT=$((CANDIDATE_COUNT + 1))
    if [ "$APPLY" = true ]; then
      rm -f -- "${file_path}"
      echo "  [REMOVED] ${rel_path}"
      REMOVED_COUNT=$((REMOVED_COUNT + 1))
    else
      echo "  [DRY-RUN] would remove: ${rel_path}"
    fi
  done < <(
    find "${AISTUDIO_DIR}" -maxdepth 1 -type f \
      \( -regextype posix-extended -regex '.*(__[0-9]+__[0-9a-fA-F]{6,12}|_[0-9a-fA-F]{8})\.[A-Za-z0-9]+$' \) \
      -print0 | sort -z
  )
else
  echo ""
  echo "[1/2] ${AISTUDIO_DIR} not present — skipping."
fi

# 2. Clean transient .tempmediaStorage/ directory if present
if [ -d "${TEMP_MEDIA_DIR}" ]; then
  echo ""
  echo "[2/2] Scanning ${TEMP_MEDIA_DIR}..."
  while IFS= read -r -d '' file_path; do
    rel_path="${file_path#"${REPO_ROOT}/"}"
    CANDIDATE_COUNT=$((CANDIDATE_COUNT + 1))
    if [ "$APPLY" = true ]; then
      rm -f -- "${file_path}"
      echo "  [REMOVED] ${rel_path}"
      REMOVED_COUNT=$((REMOVED_COUNT + 1))
    else
      echo "  [DRY-RUN] would remove: ${rel_path}"
    fi
  done < <(find "${TEMP_MEDIA_DIR}" -type f -print0 | sort -z)

  if [ "$APPLY" = true ]; then
    find "${TEMP_MEDIA_DIR}" -type d -empty -delete 2>/dev/null || true
  fi
else
  echo ""
  echo "[2/2] ${TEMP_MEDIA_DIR} not present — clean."
fi

echo ""
echo "------------------------------------------------------------"
echo " Candidates found : ${CANDIDATE_COUNT}"
if [ "$APPLY" = true ]; then
  echo " Files removed    : ${REMOVED_COUNT}"
else
  echo " Files removed    : 0 (dry-run; pass --apply to execute)"
fi
echo " Protected paths  : backend/, frontend/, deploy/, docs/ (untouched)"
echo "------------------------------------------------------------"
