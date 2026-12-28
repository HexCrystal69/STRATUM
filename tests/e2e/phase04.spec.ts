import { expect, test, type Page } from "@playwright/test";

const ADMIN_USER = process.env.STRATUM_E2E_USERNAME ?? "";
const ADMIN_PASS = process.env.STRATUM_E2E_PASSWORD ?? "";

async function ensureNavOpen(page: Page): Promise<void> {
  const openBtn = page.getByRole("button", { name: /open navigation/i });
  if (await openBtn.isVisible()) {
    await openBtn.click();
  }
}

test.describe("STRATUM Phase 04 Retrieval Workspace E2E", () => {
  test("live BM25 retrieval on pluggy, verified evidence, honest mode errors, and evaluations", async ({
    page,
  }) => {
    test.skip(!ADMIN_USER || !ADMIN_PASS, "Set STRATUM_E2E_USERNAME and STRATUM_E2E_PASSWORD.");

    await page.goto("/");
    await page.getByLabel(/username/i).fill(ADMIN_USER);
    await page.getByLabel(/password/i).fill(ADMIN_PASS);
    await page.getByRole("button", { name: /sign in/i }).click();
    await expect(page.getByRole("heading", { name: /platform dashboard/i })).toBeVisible();

    await ensureNavOpen(page);
    await page.getByRole("link", { name: /retrieval workspace/i }).click();
    await expect(page.getByRole("heading", { name: /retrieval workspace/i })).toBeVisible();

    // Honest mode readiness matrix renders B1 ready & B2-B5 offline_ml_runtime
    await expect(page.getByText("B1 · bm25", { exact: true })).toBeVisible();
    await expect(page.getByText("B2 · dense", { exact: true })).toBeVisible();
    await expect(page.getByText(/offline_ml_runtime/i).first()).toBeVisible();

    // Persisted real baseline evaluations loaded from PostgreSQL
    await expect(page.getByText(/persisted baseline evaluation runs/i)).toBeVisible();
    await expect(page.locator("tbody").getByText("bm25").first()).toBeVisible();

    // Wait for auto-selected repo + snapshot before submitting query
    await expect(page.getByLabel(/pinned snapshot/i)).toHaveValue(/^[0-9a-f]{40}$/, {
      timeout: 10_000,
    });

    // Run real live B1 BM25 query against pluggy
    await page.getByLabel(/natural-language query/i).fill("PluginManager register hook");
    await page.getByRole("button", { name: /run query/i }).click();

    await expect(page.locator("tbody").getByText(/PluginManager/i).first()).toBeVisible({
      timeout: 15_000,
    });
    await expect(page.locator("tbody").getByText(/verified/i).first()).toBeVisible();

    // Click View on rank #1 result -> exact verified source evidence
    await page.locator("tbody tr").first().getByRole("button", { name: /^view$/i }).click();
    await expect(page.getByText(/hash_verified=true/i)).toBeVisible({ timeout: 15_000 });

    // Requesting offline ML mode (dense) must return honest MODE_RUNTIME_UNAVAILABLE (no fallback!)
    await page.getByLabel(/^mode$/i).selectOption("dense");
    await page.getByRole("button", { name: /run query/i }).click();
    await expect(page.getByText(/MODE_RUNTIME_UNAVAILABLE/i)).toBeVisible({ timeout: 10_000 });

    // Requesting unimplemented Phase 05 mode (trained_stair) must return UNSUPPORTED_MODE
    await page.getByLabel(/^mode$/i).selectOption("trained_stair");
    await page.getByRole("button", { name: /run query/i }).click();
    await expect(page.getByText(/UNSUPPORTED_MODE/i)).toBeVisible({ timeout: 10_000 });

    // Logout
    await ensureNavOpen(page);
    await page.getByRole("button", { name: /sign out/i }).click();
    await expect(page.getByRole("heading", { name: /sign in to platform console/i })).toBeVisible();
  });
});
