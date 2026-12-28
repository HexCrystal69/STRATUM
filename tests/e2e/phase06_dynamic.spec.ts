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

test.describe("STRATUM Phase 06 Dynamic Memory & Fixed Routing Prototype E2E", () => {
  test("authenticated default profile shows live dynamic_memory and honest offline prototype", async ({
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

    await expect(page.getByText("DYN · dynamic_memory", { exact: true })).toBeVisible();
    await expect(page.getByText("B6+DYN · stair_dynamic_prototype", { exact: true })).toBeVisible();
    await expect(page.getByText("P1 · stratum", { exact: true })).toBeVisible();
    await expect(page.getByText("not_implemented").first()).toBeVisible();

    await expect(page.getByLabel(/pinned snapshot/i)).toHaveValue(/^[0-9a-f]{40}$/, {
      timeout: 15_000,
    });
    await expect(page.getByText(/dynamic_memory=ready/i)).toBeVisible({ timeout: 15_000 });

    await page.getByLabel(/natural-language query/i).fill("register plugin hook");
    await page.getByLabel(/^mode$/i).selectOption("dynamic_memory");
    const [dynResp] = await Promise.all([
      page.waitForResponse(
        (r) => r.url().includes("/api/v1/retrieval/query") && r.request().method() === "POST",
      ),
      page.getByRole("button", { name: /run query/i }).click(),
    ]);
    expect(dynResp.status()).toBe(200);
    const dynBody = await dynResp.json();
    expect(dynBody.mode).toBe("dynamic_memory");
    expect(dynBody.trace.algorithm_version).toBe("dynamic_bm25_v1");
    await expect(page.getByText(/algo=dynamic_bm25_v1/i)).toBeVisible();
    const abstained = page.getByText(/Abstained \(/i);
    const verifiedBadge = page.getByText("verified").first();
    await expect(abstained.or(verifiedBadge)).toBeVisible({ timeout: 10_000 });

    // If ML profile enabled, also verify live stair_dynamic_prototype (fixed RRF k0=60!)
    if (ML_PROFILE_ENABLED) {
      await page.getByLabel(/^mode$/i).selectOption("stair_dynamic_prototype");
      const [protoResp] = await Promise.all([
        page.waitForResponse(
          (r) => r.url().includes("/api/v1/retrieval/query") && r.request().method() === "POST",
        ),
        page.getByRole("button", { name: /run query/i }).click(),
      ]);
      expect(protoResp.status()).toBe(200);
      const pBody = await protoResp.json();
      expect(pBody.mode).toBe("stair_dynamic_prototype");
      expect(pBody.trace.fusion).toBe("rrf_fixed");
      expect(pBody.trace.rrf_k0).toBe(60);
      await expect(page.getByText(/fusion=rrf_fixed/i)).toBeVisible();
    }
  });
});
