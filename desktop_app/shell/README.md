# EduCloud ERP — Windows Desktop Wrapper (`desktop_app/shell/`)

Lightweight offline-capable Windows desktop shell (Electron / Chromium persistent IndexedDB & Service Worker partition) targeting `https://edu-ye.online` and `{tenant_slug}.edu-ye.online` (plus local Campus Edge LAN `*.local`).

## Security Defaults
- `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`
- Strict navigation allowlist confined to `https://edu-ye.online`, `https://*.edu-ye.online`, and Campus Edge `http://*.local`
- Persistent Chromium storage partition (`persist:educloud-erp-offline`) preserving the `eduerp_offline_outbox` IndexedDB queue across restarts

## Building the `.exe` Installer
Built automatically via GitHub Actions (`.github/workflows/build-client-apps.yml`) on `windows-latest`:

```powershell
cd desktop_app/shell
npm install
npm run build:win
```

Output installer and `.sha256` checksum are written to `desktop_app/dist/windows-shell/` and ready for upload in `/super-admin` -> **Client Releases (.apk / .exe)**.
