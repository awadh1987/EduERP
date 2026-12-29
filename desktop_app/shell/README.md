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

## Architecture Clarification (Wave 3 — `SCH-MED-016` / `SCH-LOW-005`)

- **`desktop_app/shell/` (Electron Shell):** Wraps the live HTTPS web application with `contextIsolation: true`, `sandbox: true`, single-instance locking, denied permission/webview handlers, and HTTPS-only navigation (`EDUERP_ALLOW_INSECURE_LAN=true` required only for legacy lab `.local` HTTP testing).
- **`desktop_app/scripts/build_windows_exe.ps1` + `installer/school_erp_setup.iss`:** Packages the **Flutter Windows x64** release build (`mobile_app/build/windows/x64/runner/Release`) with per-flavor Inno Setup `AppIdGuid` overrides and restricted per-user vault directory permissions (no `users-modify`).
- **`desktop_app/src/offline_desktop_core.ts`:** Shared TypeScript offline sync/vault specification module — not yet bundled into the Electron shell; tracked for future native offline desktop unification.
