"use strict";

const { app, BrowserWindow, Menu, Tray, nativeImage, shell } = require("electron");
const fs = require("fs");
const path = require("path");

const BASE_DOMAIN = (process.env.EDUERP_BASE_DOMAIN || "edu-ye.online")
  .trim()
  .toLowerCase();

const SLUG_RE = /^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$/;
let appTray = null;

function resolveAppIconPath() {
  const iconFile = process.platform === "win32" ? "icon.ico" : "icon.png";
  const candidate = path.join(__dirname, "assets", iconFile);
  return fs.existsSync(candidate) ? candidate : undefined;
}

function resolveTargetOrigin() {
  const argTenant = process.argv.find((a) => a.startsWith("--tenant="));
  const rawSlug = (
    (argTenant ? argTenant.split("=", 2)[1] : "") ||
    process.env.EDUERP_TENANT_SLUG ||
    ""
  )
    .trim()
    .toLowerCase();

  if (rawSlug && SLUG_RE.test(rawSlug)) {
    return `https://${rawSlug}.${BASE_DOMAIN}`;
  }
  return `https://${BASE_DOMAIN}`;
}

function isAllowedNavigationUrl(targetUrl) {
  try {
    const parsed = new URL(targetUrl);
    if (parsed.protocol === "https:") {
      const host = parsed.hostname.toLowerCase();
      return host === BASE_DOMAIN || host.endsWith(`.${BASE_DOMAIN}`);
    }
    if (
      process.env.EDUERP_ALLOW_INSECURE_LAN === "true" &&
      parsed.protocol === "http:" &&
      parsed.hostname.toLowerCase().endsWith(".local")
    ) {
      return true;
    }
    return false;
  } catch {
    return false;
  }
}

let primaryWindow = null;

function createMainWindow() {
  const startUrl = resolveTargetOrigin();
  const iconPath = resolveAppIconPath();

  const win = new BrowserWindow({
    width: 1366,
    height: 860,
    minWidth: 1024,
    minHeight: 680,
    title: "EduCloud ERP — سحابة التعليم المؤسسي",
    icon: iconPath,
    autoHideMenuBar: true,
    backgroundColor: "#1E1B4B",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      partition: "persist:educloud-erp-offline",
    },
  });

  if (iconPath && !appTray) {
    try {
      const trayImg = nativeImage.createFromPath(iconPath);
      if (!trayImg.isEmpty()) {
        appTray = new Tray(trayImg);
        appTray.setToolTip("EduCloud ERP — سحابة التعليم المؤسسي");
        appTray.setContextMenu(
          Menu.buildFromTemplate([
            {
              label: "Open EduCloud ERP",
              click: () => {
                if (win.isMinimized()) win.restore();
                win.show();
                win.focus();
              },
            },
            { type: "separator" },
            { label: "Quit", role: "quit" },
          ]),
        );
        appTray.on("double-click", () => {
          if (win.isMinimized()) win.restore();
          win.show();
          win.focus();
        });
      }
    } catch {
      // Tray is optional on headless/unsupported window managers
    }
  }

  win.webContents.session.setPermissionRequestHandler((_wc, _permission, callback) => {
    callback(false);
  });

  win.webContents.on("will-attach-webview", (event) => {
    event.preventDefault();
  });

  win.webContents.setWindowOpenHandler(({ url }) => {
    if (isAllowedNavigationUrl(url)) {
      return { action: "allow" };
    }
    if (url.startsWith("https://")) {
      shell.openExternal(url).catch(() => { });
    }
    return { action: "deny" };
  });

  win.webContents.on("will-navigate", (event, url) => {
    if (!isAllowedNavigationUrl(url)) {
      event.preventDefault();
      if (url.startsWith("https://")) {
        shell.openExternal(url).catch(() => { });
      }
    }
  });

  win.loadURL(startUrl).catch(() => {
    const safeUrlJson = JSON.stringify(startUrl);
    win.loadURL(
      `data:text/html;charset=utf-8,${encodeURIComponent(`<!doctype html>
<html lang="ar" dir="rtl"><body style="margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#070b14;color:#f8fafc;font-family:Segoe UI,sans-serif;text-align:center;padding:24px;">
<div style="max-width:460px;background:#0f172a;border:1px solid #334155;border-radius:16px;padding:28px;">
<h2>🟠 تعذر الاتصال بالخادم — Offline</h2>
<p style="color:#cbd5e1;font-size:14px;">تحقق من اتصال الإنترنت أو خادم الحرم المحلي ثم أعد المحاولة.</p>
<button id="retry-btn" type="button" style="background:#4f46e5;color:#fff;border:0;border-radius:10px;padding:10px 18px;font-weight:700;cursor:pointer;">إعادة المحاولة / Retry</button>
<script>document.getElementById("retry-btn").addEventListener("click",function(){location.href=${safeUrlJson};});</script>
</div></body></html>`)}`,
    );
  });
  primaryWindow = win;
}

const gotSingleInstanceLock = app.requestSingleInstanceLock();
if (!gotSingleInstanceLock) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (primaryWindow) {
      if (primaryWindow.isMinimized()) primaryWindow.restore();
      primaryWindow.show();
      primaryWindow.focus();
    }
  });
}

app.setName("EduCloud ERP");
if (typeof app.setAboutPanelOptions === "function") {
  const crestPath = path.join(__dirname, "assets", "crest.png");
  app.setAboutPanelOptions({
    applicationName: "EduCloud ERP — سحابة التعليم المؤسسي",
    applicationVersion: app.getVersion(),
    copyright: "© EduCloud ERP (edu-ye.online)",
    iconPath: fs.existsSync(crestPath) ? crestPath : resolveAppIconPath(),
  });
}

app.whenReady().then(() => {
  if (!gotSingleInstanceLock) return;
  createMainWindow();
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createMainWindow();
  });
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});
