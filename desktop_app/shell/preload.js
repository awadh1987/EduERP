"use strict";

const { contextBridge } = require("electron");

contextBridge.exposeInMainWorld("eduCloudDesktopShell", {
  runtime: "electron",
  platform: process.platform,
  arch: process.arch,
  version: process.env.npm_package_version || "2.8.0",
});
