import { expect, test, type Page } from "@playwright/test";

const ADMIN_USER = process.env.STRATUM_E2E_USERNAME ?? "";
const ADMIN_PASS = process.env.STRATUM_E2E_PASSWORD ?? "";

async function ensureNavOpen(page: Page): Promise<void> {
  const openBtn = page.getByRole("button", { name: /open navigation/i });
  if (await openBtn.isVisible()) {
    await openBtn.click();
  }
}

test.describe("STRATUM Phase 01 Real Full-Stack Browser E2E", () => {
  test("login, check readiness, verify repos, run diagnostic job, reload persistence, logout", async ({
    page,
    request,
  }, testInfo) => {
    test.skip(!ADMIN_USER || !ADMIN_PASS, "Set STRATUM_E2E_USERNAME and STRATUM_E2E_PASSWORD.");

    // Direct unauthenticated API call must fail 401
    const unauth = await request.get("/api/v1/auth/me");
    expect(unauth.status()).toBe(401);

    await page.goto("/");
    await expect(page.getByRole("heading", { name: /sign in to platform console/i })).toBeVisible();

    await page.getByLabel(/username/i).fill(ADMIN_USER);
    await page.getByLabel(/password/i).fill(ADMIN_PASS);
    await page.getByRole("button", { name: /sign in/i }).click();

    // Dashboard shows live readiness and honest unconfigured model state
    await expect(page.getByRole("heading", { name: /platform dashboard/i })).toBeVisible();
    await expect(page.getByText(/at_head:0004_phase04_evaluations/i)).toBeVisible();
    await expect(page.getByText(/not configured/i)).toBeVisible();
    await expect(page.getByText(ADMIN_USER, { exact: true }).first()).toBeVisible();

    // Repositories page reflects actual database state (no fabricated repos)
    await ensureNavOpen(page);
    await page.getByRole("link", { name: /^repositories$/i }).click();
    await expect(page.getByRole("heading", { name: /^repositories$/i })).toBeVisible();
    const repoResp = await page.request.get("/api/v1/repositories?limit=25&offset=0");
    expect(repoResp.status()).toBe(200);
    const repoData = (await repoResp.json()) as { total: number };
    if (repoData.total === 0) {
      await expect(page.getByText(/no repositories registered/i)).toBeVisible();
    }

    // Navigate to Jobs Monitor and enqueue a unique safe diagnostic job
    const uniqueNote = `e2e-${testInfo.project.name}-${Date.now()}`;
    await ensureNavOpen(page);
    await page.getByRole("link", { name: /jobs monitor/i }).click();
    await expect(page.getByRole("heading", { name: /jobs monitor/i })).toBeVisible();

    await page.getByLabel(/optional note/i).fill(uniqueNote);
    await page.getByRole("button", { name: /run diagnostic job/i }).click();

    const jobRow = page.locator("tbody tr", { hasText: uniqueNote });
    await expect(jobRow).toBeVisible({ timeout: 15_000 });
    await expect(jobRow.getByText(/succeeded/i)).toBeVisible({ timeout: 30_000 });
    await expect(jobRow.getByText(/0004_phase04_evaluations/)).toBeVisible();

    // Reload and confirm session + persisted job row survive
    await page.reload();
    await expect(page.getByRole("heading", { name: /jobs monitor/i })).toBeVisible();
    const reloadedRow = page.locator("tbody tr", { hasText: uniqueNote });
    await expect(reloadedRow).toBeVisible({ timeout: 15_000 });
    await expect(reloadedRow.getByText(/succeeded/i)).toBeVisible();

    // Logout clears session and blocks protected routes
    await ensureNavOpen(page);
    await page.getByRole("button", { name: /sign out/i }).click();
    await expect(page.getByRole("heading", { name: /sign in to platform console/i })).toBeVisible();

    await page.goto("/jobs");
    await expect(page.getByRole("heading", { name: /sign in to platform console/i })).toBeVisible();

    const postLogoutMe = await page.request.get("/api/v1/auth/me");
    expect(postLogoutMe.status()).toBe(401);
  });
});
