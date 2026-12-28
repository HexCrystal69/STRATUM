import { expect, test, type Page } from "@playwright/test";

const ADMIN_USER = process.env.STRATUM_E2E_USERNAME ?? "";
const ADMIN_PASS = process.env.STRATUM_E2E_PASSWORD ?? "";

const C0_SHA = process.env.STRATUM_E2E_C0_SHA ?? "";
const C1_SHA = process.env.STRATUM_E2E_C1_SHA ?? "";
const C2_SHA = process.env.STRATUM_E2E_C2_SHA ?? "";
const C3_SHA = process.env.STRATUM_E2E_C3_SHA ?? "";
const C4_SHA = process.env.STRATUM_E2E_C4_SHA ?? "";

async function ensureNavOpen(page: Page): Promise<void> {
  const openBtn = page.getByRole("button", { name: /open navigation/i });
  if (await openBtn.isVisible()) {
    await openBtn.click();
  }
}

test.describe("STRATUM Phase 03 Snapshot Explorer, Sync & Diff E2E", () => {
  test("browse pluggy snapshot explorer lazily with verified evidence and noop diff", async ({
    page,
  }) => {
    test.skip(!ADMIN_USER || !ADMIN_PASS, "Set STRATUM_E2E_USERNAME and STRATUM_E2E_PASSWORD.");

    await page.goto("/");
    await page.getByLabel(/username/i).fill(ADMIN_USER);
    await page.getByLabel(/password/i).fill(ADMIN_PASS);
    await page.getByRole("button", { name: /sign in/i }).click();
    await expect(page.getByRole("heading", { name: /platform dashboard/i })).toBeVisible();

    await ensureNavOpen(page);
    await page.getByRole("link", { name: /^repositories$/i }).click();
    await expect(page.getByRole("heading", { name: /^repositories$/i })).toBeVisible();

    const snapLink = page.getByRole("link", { name: /snapshots/i }).first();
    await expect(snapLink).toBeVisible({ timeout: 15_000 });
    await snapLink.click();

    await expect(page.getByRole("heading", { name: /snapshot explorer/i })).toBeVisible();
    await expect(page.getByText(/current/i).first()).toBeVisible();
    await expect(page.getByText(/same_snapshot_noop/i)).toBeVisible({ timeout: 15_000 });

    // Expand a module in the lazy tree and verify inert evidence viewer renders hash_verified=true
    const expandBtn = page.getByRole("button", { name: /^expand /i }).first();
    await expect(expandBtn).toBeVisible({ timeout: 15_000 });
    await expandBtn.click();

    const firstSym = page.locator('button.mono[title*="::"]').first();
    await expect(firstSym).toBeVisible({ timeout: 15_000 });
    await firstSym.click();
    await expect(page.getByText(/hash_verified=true/i)).toBeVisible({ timeout: 15_000 });

    // Logout
    await ensureNavOpen(page);
    await page.getByRole("button", { name: /sign out/i }).click();
    await expect(page.getByRole("heading", { name: /sign in to platform console/i })).toBeVisible();
  });

  test("full C0->C4 fixture sync, diff inspection, and historical C0 revisit on isolated stack", async ({
    page,
  }, testInfo) => {
    test.skip(
      !ADMIN_USER || !ADMIN_PASS || !C0_SHA || !C1_SHA || !C2_SHA || !C3_SHA || !C4_SHA,
      "Set STRATUM_E2E_C0_SHA..C4_SHA on isolated fixture Compose stack.",
    );

    const repoName = `fx-e2e-${testInfo.project.name}-${Date.now()}`;
    await page.goto("/");
    await page.getByLabel(/username/i).fill(ADMIN_USER);
    await page.getByLabel(/password/i).fill(ADMIN_PASS);
    await page.getByRole("button", { name: /sign in/i }).click();
    await expect(page.getByRole("heading", { name: /platform dashboard/i })).toBeVisible();

    await ensureNavOpen(page);
    await page.getByRole("link", { name: /^repositories$/i }).click();
    await page.getByLabel(/repository name/i).fill(repoName);
    await page.getByLabel(/origin kind/i).selectOption("local_fixture");
    await page.getByLabel(/exact commit sha/i).fill(C0_SHA);
    await page.getByRole("button", { name: /register & ingest/i }).click();

    const repoRow = page.locator("tbody tr", { hasText: repoName });
    await expect(repoRow).toBeVisible({ timeout: 15_000 });
    await expect(repoRow.getByText(/ready/i)).toBeVisible({ timeout: 30_000 });

    await repoRow.getByRole("link", { name: /snapshots/i }).click();
    await expect(page.getByRole("heading", { name: new RegExp(repoName, "i") })).toBeVisible();

    // Sync sequentially C1 -> C2 -> C3 -> C4
    for (const sha of [C1_SHA, C2_SHA, C3_SHA, C4_SHA]) {
      await page.getByLabel(/target commit sha/i).fill(sha);
      await page.getByRole("button", { name: /sync commit/i }).click();
      await expect(page.getByText(sha.slice(0, 12)).first()).toBeVisible({ timeout: 45_000 });
      await expect(page.getByText(/succeeded/i)).toBeVisible({ timeout: 15_000 });
    }

    // Re-sync current C4 -> idempotent no-op
    await page.getByLabel(/target commit sha/i).fill(C4_SHA);
    await page.getByRole("button", { name: /sync commit/i }).click();
    await expect(page.getByText(/idempotent no-op/i)).toBeVisible({ timeout: 15_000 });

    // Check C2 -> C3 diff shows deleted old_verify and ambiguous_match in visible table cells
    await page.getByLabel(/from snapshot/i).selectOption(C2_SHA);
    await page.getByLabel(/to snapshot/i).selectOption(C3_SHA);
    await expect(page.locator("tbody").getByText(/old_verify/i).first()).toBeVisible({
      timeout: 15_000,
    });
    await expect(page.locator("tbody").getByText(/ambiguous_match/i).first()).toBeVisible({
      timeout: 15_000,
    });

    // Click Old evidence on deleted old_verify row -> verifies historical C2/C0 evidence intact
    const oldVerifyRow = page.locator("tbody tr", { hasText: "pkg/auth/legacy.py::old_verify" });
    await oldVerifyRow.getByRole("button", { name: /^old$/i }).click();
    await expect(page.getByText(/hash_verified=true/i)).toBeVisible({ timeout: 15_000 });
    await expect(page.locator("pre code")).toContainText("def old_verify");

    // Verify C0 historical snapshot is accessible (click Inspect if not already Selected)
    const c0Row = page.locator("tbody tr", { hasText: C0_SHA.slice(0, 12) });
    const c0Btn = c0Row.getByRole("button");
    await expect(c0Btn).toBeVisible();
    if ((await c0Btn.textContent())?.match(/inspect/i)) {
      await c0Btn.click();
    }
    await expect(c0Row.getByRole("button", { name: /selected/i })).toBeVisible();
  });
});
