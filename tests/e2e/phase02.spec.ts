import { expect, test, type Page } from "@playwright/test";

const ADMIN_USER = process.env.STRATUM_E2E_USERNAME ?? "";
const ADMIN_PASS = process.env.STRATUM_E2E_PASSWORD ?? "";
const SAMPLE_REPO_URL =
  process.env.STRATUM_E2E_SAMPLE_URL ?? "https://github.com/pytest-dev/pluggy";
const SAMPLE_COMMIT_SHA =
  process.env.STRATUM_E2E_SAMPLE_SHA ?? "0484f3b0ac17c056a1ddcb0edf1cde924146b63f";

async function ensureNavOpen(page: Page): Promise<void> {
  const openBtn = page.getByRole("button", { name: /open navigation/i });
  if (await openBtn.isVisible()) {
    await openBtn.click();
  }
}

test.describe("STRATUM Phase 02 Real Repository Ingestion E2E", () => {
  test("rejects disallowed URL, ingests licensed sample repo, inspects verified evidence", async ({
    page,
  }, testInfo) => {
    test.skip(!ADMIN_USER || !ADMIN_PASS, "Set STRATUM_E2E_USERNAME and STRATUM_E2E_PASSWORD.");

    await page.goto("/");
    await page.getByLabel(/username/i).fill(ADMIN_USER);
    await page.getByLabel(/password/i).fill(ADMIN_PASS);
    await page.getByRole("button", { name: /sign in/i }).click();
    await expect(page.getByRole("heading", { name: /platform dashboard/i })).toBeVisible();

    await ensureNavOpen(page);
    await page.getByRole("link", { name: /^repositories$/i }).click();
    await expect(page.getByRole("heading", { name: /^repositories$/i })).toBeVisible();

    // 1. Disallowed URL is visibly rejected by backend policy
    await page.getByLabel(/repository name/i).fill("evil-reject");
    await page.getByLabel(/origin https url/i).fill("https://127.0.0.1/evil/repo");
    await page.getByLabel(/exact commit sha/i).fill(SAMPLE_COMMIT_SHA);
    await page.getByRole("button", { name: /register & ingest/i }).click();
    await expect(page.getByRole("alert")).toBeVisible();

    // 2. Register real licensed public Python repository (pytest-dev/pluggy, MIT)
    const repoName = `pluggy-${testInfo.project.name}`;
    await page.getByLabel(/repository name/i).fill(repoName);
    await page.getByLabel(/origin https url/i).fill(SAMPLE_REPO_URL);
    await page.getByLabel(/exact commit sha/i).fill(SAMPLE_COMMIT_SHA);
    await page.getByRole("button", { name: /register & ingest/i }).click();

    await expect(page.getByRole("status")).toContainText(/enqueued ingestion job/i);

    const row = page.locator("tbody tr", { hasText: SAMPLE_COMMIT_SHA.slice(0, 12) }).first();
    await expect(row).toBeVisible({ timeout: 20_000 });
    await expect(row.getByText(/ready/i)).toBeVisible({ timeout: 120_000 });

    // 3. Open minimal read-only structure preview & view verified inert evidence
    await row.getByRole("button", { name: /inspect/i }).click();
    await expect(page.getByText(/structure preview/i)).toBeVisible();
    const viewBtn = page.getByRole("button", { name: /^view$/i }).first();
    await expect(viewBtn).toBeVisible({ timeout: 15_000 });
    await viewBtn.click();
    await expect(page.getByText(/hash_verified=true/i)).toBeVisible({ timeout: 15_000 });

    await ensureNavOpen(page);
    await page.getByRole("button", { name: /sign out/i }).click();
    await expect(page.getByRole("heading", { name: /sign in to platform console/i })).toBeVisible();
  });
});
