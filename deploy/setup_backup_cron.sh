#!/usr/bin/env bash
set -euo pipefail

# Automated GFS Encrypted Backup, Weekly Disk Cleanup & Off-Site S3/R2 Mirror Cron Installer
REPO_DIR="${1:-/opt/school-erp-saas}"
PYTHON_BIN="${REPO_DIR}/.venv/bin/python"
BACKUP_SCRIPT="${REPO_DIR}/backend/backup_and_recovery_manager.py"
OFFSITE_SCRIPT="${REPO_DIR}/backend/offsite_s3_r2_sync.py"
BACKUP_DIR="/var/backups/school-erp"

mkdir -p "${BACKUP_DIR}" /var/log
chmod 700 "${BACKUP_DIR}"

# Daily 02:00 AM full encrypted GFS backup + off-site S3/R2 mirror
# Sunday 04:00 AM automated expired-snapshot cleanup + remote prune
(
  crontab -l 2>/dev/null | grep -v "backup_and_recovery_manager.py" || true
  echo "0 2 * * * cd ${REPO_DIR}/backend && ${PYTHON_BIN} ${BACKUP_SCRIPT} backup-system >> /var/log/erp_backup.log 2>&1 && ${PYTHON_BIN} ${OFFSITE_SCRIPT} >> /var/log/erp_backup.log 2>&1"
  echo "0 4 * * 0 cd ${REPO_DIR}/backend && ${PYTHON_BIN} ${BACKUP_SCRIPT} cleanup >> /var/log/erp_cleanup.log 2>&1 && ${PYTHON_BIN} ${OFFSITE_SCRIPT} >> /var/log/erp_cleanup.log 2>&1"
) | crontab -

echo "[OK] Installed automated Daily/Weekly/Monthly GFS backup, S3/R2 mirror, and Sunday cleanup cron jobs."
crontab -l | grep "backup_and_recovery_manager.py"
