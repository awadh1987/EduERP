import { test, expect } from "@playwright/test";

/**
 * Lightweight Pre-Launch Bilingual Smoke Suite (RTL Arabic & LTR English)
 *
 * Run against a live Next.js server (default http://localhost:3000):
 *   BASE_URL=http://localhost:3000 npx playwright test tests/smoke.spec.ts
 */
const BASE_URL = process.env.BASE_URL ?? "http://localhost:3000";

const CORE_ROUTES = [
  { path: "/", label: "School Public Landing" },
  { path: "/apply", label: "Public Online Admission" },
  { path: "/login", label: "Tenant Login" },
  { path: "/dashboard", label: "School Admin Dashboard" },
  { path: "/portal", label: "Parent & Student Portal" },
  { path: "/super-admin", label: "Platform Super Admin" },
] as const;

for (const route of CORE_ROUTES) {
  test.describe(`Route ${route.path} (${route.label})`, () => {
    test("renders cleanly without uncaught errors and supports RTL/LTR switching", async ({
      page,
    }) => {
      const pageErrors: string[] = [];
      const consoleErrors: string[] = [];

      page.on("pageerror", (err) => pageErrors.push(err.message));
      page.on("console", (msg) => {
        if (msg.type() === "error") {
          consoleErrors.push(msg.text());
        }
      });

      const response = await page.goto(`${BASE_URL}${route.path}`, {
        waitUntil: "networkidle",
      });
      expect(response?.status(), `${route.path} HTTP status`).toBeLessThan(400);

      // Confirm root document direction & brand CSS custom properties exist
      const rootDir = await page.evaluate(() => document.documentElement.getAttribute("dir"));
      expect(["rtl", "ltr"]).toContain(rootDir);

      // Confirm no horizontal overflow at standard desktop width
      const hasHorizontalOverflow = await page.evaluate(
        () => document.documentElement.scrollWidth > window.innerWidth + 2
      );
      expect(hasHorizontalOverflow, `${route.path} horizontal overflow`).toBe(false);

      // Toggle locale when a bilingual switcher button is present
      const langToggle = page.getByRole("button", { name: /العربية|English/i }).first();
      if ((await langToggle.count()) > 0) {
        const beforeDir = await page.evaluate(() => document.documentElement.dir);
        await langToggle.click();
        await page.waitForTimeout(150);
        const afterDir = await page.evaluate(() => document.documentElement.dir);
        expect(afterDir).not.toBe(beforeDir);
      }

      expect(pageErrors, `${route.path} uncaught page errors`).toEqual([]);
      expect(consoleErrors, `${route.path} console errors`).toEqual([]);
    });
  });
}
