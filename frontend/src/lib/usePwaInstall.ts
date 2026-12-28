"use client";

import { useCallback, useEffect, useState } from "react";

export type PwaClientOs = "android" | "windows" | "ios" | "macos" | "linux" | "other";

export interface BeforeInstallPromptEvent extends Event {
  readonly platforms?: string[];
  readonly userChoice: Promise<{ outcome: "accepted" | "dismissed"; platform: string }>;
  prompt(): Promise<void>;
}

// Module-level shared store so beforeinstallprompt captured anywhere is available across views
let sharedDeferredPrompt: BeforeInstallPromptEvent | null = null;
let listenersInitialized = false;
const subscribers = new Set<() => void>();

function notifySubscribers() {
  subscribers.forEach((cb) => {
    try {
      cb();
    } catch {
      // ignore subscriber failure
    }
  });
}

function detectClientOs(): PwaClientOs {
  if (typeof navigator === "undefined") return "other";
  const ua = navigator.userAgent || "";
  if (/iphone|ipad|ipod/i.test(ua)) return "ios";
  if (/android/i.test(ua)) return "android";
  if (/windows|win32|win64/i.test(ua)) return "windows";
  if (/macintosh|mac os x/i.test(ua)) return "macos";
  if (/linux/i.test(ua)) return "linux";
  return "other";
}

function checkStandaloneInstalled(): boolean {
  if (typeof window === "undefined") return false;
  const mediaStandalone =
    typeof window.matchMedia === "function" &&
    (window.matchMedia("(display-mode: standalone)").matches ||
      window.matchMedia("(display-mode: window-controls-overlay)").matches);
  const iosStandalone = Boolean(
    (window.navigator as Navigator & { standalone?: boolean }).standalone,
  );
  return Boolean(mediaStandalone || iosStandalone);
}

function ensureGlobalPwaListeners() {
  if (listenersInitialized || typeof window === "undefined") return;
  listenersInitialized = true;

  window.addEventListener("beforeinstallprompt", (e: Event) => {
    e.preventDefault();
    sharedDeferredPrompt = e as BeforeInstallPromptEvent;
    notifySubscribers();
  });

  window.addEventListener("appinstalled", () => {
    sharedDeferredPrompt = null;
    notifySubscribers();
  });
}

export function registerPwaServiceWorker(): void {
  if (typeof window === "undefined" || !("serviceWorker" in navigator)) return;
  if (window.location.protocol !== "https:" && window.location.hostname !== "localhost" && window.location.hostname !== "127.0.0.1") {
    return;
  }
  navigator.serviceWorker
    .register("/sw.js", { scope: "/" })
    .catch(() => {
      // Keep UI resilient if SW registration is blocked by privacy extensions
    });
}

export function usePwaInstallPrompt() {
  const [canNativePrompt, setCanNativePrompt] = useState(false);
  const [isInstalled, setIsInstalled] = useState(false);
  const [os, setOs] = useState<PwaClientOs>("other");
  const [isInstalling, setIsInstalling] = useState(false);
  const [instructionsOpen, setInstructionsOpen] = useState(false);
  const [lastOutcome, setLastOutcome] = useState<"accepted" | "dismissed" | "manual" | null>(null);

  useEffect(() => {
    ensureGlobalPwaListeners();
    setOs(detectClientOs());
    setIsInstalled(checkStandaloneInstalled());
    setCanNativePrompt(Boolean(sharedDeferredPrompt));

    const syncState = () => {
      setCanNativePrompt(Boolean(sharedDeferredPrompt));
      setIsInstalled(checkStandaloneInstalled());
    };

    subscribers.add(syncState);
    const mq =
      typeof window.matchMedia === "function"
        ? window.matchMedia("(display-mode: standalone)")
        : null;
    const onMqChange = () => syncState();
    mq?.addEventListener?.("change", onMqChange);

    return () => {
      subscribers.delete(syncState);
      mq?.removeEventListener?.("change", onMqChange);
    };
  }, []);

  const promptInstall = useCallback(async () => {
    if (checkStandaloneInstalled()) {
      setIsInstalled(true);
      setLastOutcome("accepted");
      return "accepted" as const;
    }

    if (sharedDeferredPrompt) {
      setIsInstalling(true);
      try {
        await sharedDeferredPrompt.prompt();
        const choice = await sharedDeferredPrompt.userChoice;
        if (choice.outcome === "accepted") {
          sharedDeferredPrompt = null;
          setCanNativePrompt(false);
          setIsInstalled(true);
          setLastOutcome("accepted");
          notifySubscribers();
          return "accepted" as const;
        }
        setLastOutcome("dismissed");
        return "dismissed" as const;
      } catch {
        setInstructionsOpen(true);
        setLastOutcome("manual");
        return "manual" as const;
      } finally {
        setIsInstalling(false);
      }
    }

    // Native browser install prompt not fired yet (iOS Safari, Firefox, or already dismissed):
    // open OS-aware helper dialog with clear instructions.
    setInstructionsOpen(true);
    setLastOutcome("manual");
    return "manual" as const;
  }, []);

  return {
    canNativePrompt,
    isInstalled,
    os,
    isInstalling,
    lastOutcome,
    instructionsOpen,
    setInstructionsOpen,
    promptInstall,
  };
}
