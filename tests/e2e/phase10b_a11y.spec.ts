import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const BASE_URL = process.env.STRATUM_E2E_BASE_URL || "http://127.0.0.1:3000";
const USERNAME = process.env.STRATUM_E2E_USERNAME || "";
const PASSWORD = process.env.STRATUM_E2E_PASSWORD || "";

test.describe("Phase 10B — Automated Accessibility (axe-core) & Keyboard Focus", () => {
  test("desktop: login + core authenticated screens have zero critical/serious axe violations", async ({
    page,
  }) => {
    test.skip(!USERNAME || !PASSWORD, "E2E credentials not provided.");
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto(`${BASE_URL}/login`, { waitUntil: "networkidle" });

    // Login screen axe scan
    const loginAxe = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa"])
      .analyze();
    const loginBad = loginAxe.violations.filter(
      (v) => v.impact === "critical" || v.impact === "serious",
    );
    expect(loginBad, `Login axe violations: ${JSON.stringify(loginBad)}`).toEqual([]);

    // Keyboard Tab reachability on login
    await page.keyboard.press("Tab");
    const focusedTag = await page.evaluate(() => document.activeElement?.tagName ?? "");
    expect(["INPUT", "BUTTON", "A"]).toContain(focusedTag);

    await page.getByLabel(/username/i).fill(USERNAME);
    await page.getByLabel(/password/i).fill(PASSWORD);
    await page.getByRole("button", { name: /sign in/i }).click();
    await expect(page).not.toHaveURL(/\/login/, { timeout: 15_000 });

    const routes = ["/", "/repositories", "/search", "/models", "/benchmarks", "/jobs"];
    const summary: Record<string, { critical: number; serious: number; moderate: number; minor: number }> = {};

    for (const r of routes) {
      await page.goto(`${BASE_URL}${r}`, { waitUntil: "networkidle" });
      await page.waitForTimeout(400);
      const res = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa"])
        .analyze();
      const counts = { critical: 0, serious: 0, moderate: 0, minor: 0 };
      for (const v of res.violations) {
        if (v.impact && v.impact in counts) {
          counts[v.impact as keyof typeof counts] += 1;
        }
      }
      summary[r] = counts;
      const severe = res.violations.filter(
        (v) => v.impact === "critical" || v.impact === "serious",
      );
      expect(
        severe,
        `Route ${r} severe axe violations: ${JSON.stringify(
          severe.map((s) => ({ id: s.id, impact: s.impact, nodes: s.nodes.length })),
        )}`,
      ).toEqual([]);
    }
    console.log("AXE_DESKTOP_SUMMARY=" + JSON.stringify(summary));
  });

  test("mobile (390x844): login + dashboard zero critical/serious axe violations", async ({
    page,
  }) => {
    test.skip(!USERNAME || !PASSWORD, "E2E credentials not provided.");
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(`${BASE_URL}/login`, { waitUntil: "networkidle" });
    await page.getByLabel(/username/i).fill(USERNAME);
    await page.getByLabel(/password/i).fill(PASSWORD);
    await page.getByRole("button", { name: /sign in/i }).click();
    await expect(page).not.toHaveURL(/\/login/, { timeout: 15_000 });
    await page.waitForTimeout(400);
    const res = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa"])
      .analyze();
    const severe = res.violations.filter(
      (v) => v.impact === "critical" || v.impact === "serious",
    );
    expect(
      severe,
      `Mobile dashboard severe axe violations: ${JSON.stringify(
        severe.map((s) => ({ id: s.id, impact: s.impact, nodes: s.nodes.length })),
      )}`,
    ).toEqual([]);
  });
});
