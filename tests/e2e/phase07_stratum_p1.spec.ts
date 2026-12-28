import { expect, test, type Page } from "@playwright/test";

const ADMIN_USER = process.env.STRATUM_E2E_USERNAME ?? "";
const ADMIN_PASS = process.env.STRATUM_E2E_PASSWORD ?? "";
const ML_PROFILE_ENABLED = process.env.STRATUM_E2E_ML_PROFILE === "1";

async function ensureNavOpen(page: Page): Promise<void> {
  const openBtn = page.getByRole("button", { name: /open navigation/i });
  if (await openBtn.isVisible()) {
    await openBtn.click();
  }
}

test.describe("STRATUM Phase 07 P1 Adaptive Routing E2E", () => {
  test("authenticated desktop & mobile P1 stratum shows honest status and live adaptive route", async ({
    page,
  }) => {
    test.skip(!ADMIN_USER || !ADMIN_PASS, "Set STRATUM_E2E_USERNAME and STRATUM_E2E_PASSWORD.");
    test.setTimeout(90_000);

    await page.goto("/");
    await page.getByLabel(/username/i).fill(ADMIN_USER);
    await page.getByLabel(/password/i).fill(ADMIN_PASS);
    await page.getByRole("button", { name: /sign in/i }).click();
    await expect(page.getByRole("heading", { name: /platform dashboard/i })).toBeVisible();

    await ensureNavOpen(page);
    await page.getByRole("link", { name: /retrieval workspace/i }).click();
    await expect(page.getByRole("heading", { name: /retrieval workspace/i })).toBeVisible();
    await expect(page.getByText("P1 · stratum", { exact: true })).toBeVisible();
    await expect(page.getByLabel(/pinned snapshot/i)).toHaveValue(/^[0-9a-f]{40}$/, {
      timeout: 15_000,
    });

    await page.getByLabel(/natural-language query/i).fill("Register a plugin and return its name");
    await page.getByLabel(/^mode$/i).selectOption("stratum");

    const [resp] = await Promise.all([
      page.waitForResponse(
        (r) => r.url().includes("/api/v1/retrieval/query") && r.request().method() === "POST",
      ),
      page.getByRole("button", { name: /run query/i }).click(),
    ]);

    if (!ML_PROFILE_ENABLED) {
      expect(resp.status()).toBe(503);
      await expect(page.getByText(/MODE_RUNTIME_UNAVAILABLE/i)).toBeVisible();
    } else {
      expect(resp.status()).toBe(200);
      const body = await resp.json();
      expect(body.mode).toBe("stratum");
      expect(body.trace.router_policy_version).toBe("router_policy_v1");
      expect(body.trace.degraded).toBe(false);
      await expect(page.getByText(/p1_action=/i)).toBeVisible();
      const abstained = page.getByText(/Abstained \(/i);
      const verifiedBadge = page.getByText("verified").first();
      await expect(abstained.or(verifiedBadge)).toBeVisible({ timeout: 15_000 });
    }
  });
});
