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

test.describe("STRATUM Phase 05 Full-Stack Live B6 STAIR E2E", () => {
  test("real browser -> nginx -> Docker FastAPI -> loopback GPU ML sidecar for B6 trained_stair", async ({
    page,
  }) => {
    test.skip(!ML_PROFILE_ENABLED, "Run with STRATUM_E2E_ML_PROFILE=1 when ML sidecar is attached.");
    test.skip(!ADMIN_USER || !ADMIN_PASS, "Set STRATUM_E2E_USERNAME and STRATUM_E2E_PASSWORD.");
    test.setTimeout(120_000);

    await page.goto("/");
    await page.getByLabel(/username/i).fill(ADMIN_USER);
    await page.getByLabel(/password/i).fill(ADMIN_PASS);
    await page.getByRole("button", { name: /sign in/i }).click();
    await expect(page.getByRole("heading", { name: /platform dashboard/i })).toBeVisible();

    await ensureNavOpen(page);
    await page.getByRole("link", { name: /retrieval workspace/i }).click();
    await expect(page.getByRole("heading", { name: /retrieval workspace/i })).toBeVisible();

    await expect(page.getByText("B6 · trained_stair", { exact: true })).toBeVisible();
    await expect(page.getByText("P1 · stratum", { exact: true })).toBeVisible();
    await expect(page.getByText("not_implemented").first()).toBeVisible();

    await expect(page.getByLabel(/pinned snapshot/i)).toHaveValue(/^[0-9a-f]{40}$/, {
      timeout: 15_000,
    });
    await page.getByLabel(/natural-language query/i).fill("Register a plugin and return its name");
    await page.getByLabel(/^mode$/i).selectOption("trained_stair");

    const [resp] = await Promise.all([
      page.waitForResponse(
        (r) => r.url().includes("/api/v1/retrieval/query") && r.request().method() === "POST",
      ),
      page.getByRole("button", { name: /run query/i }).click(),
    ]);
    expect(resp.status()).toBe(200);
    const body = await resp.json();
    expect(body.mode).toBe("trained_stair");
    expect(body.model_id).toBe("Qwen/Qwen2.5-Coder-1.5B-Instruct");
    expect(body.model_revision).toBe("2e1fd397ee46e1388853d2af2c993145b0f1098a");
    expect(body.trace.served_by).toBe("local_ml_sidecar");
    expect(body.trace.variant).toBe("b6_stair_v3_seed42");
    expect(body.trace.target_format_version).toBe("stratum_addr_v1");
    expect(String(body.trace.trie_sha256)).toMatch(/^[0-9a-f]{64}$/);
    expect(String(body.trace.adapter_sha256)).toMatch(/^[0-9a-f]{64}$/);
    expect(body.raw_invalid_count).toBe(0);
    expect(body.rejected_count).toBe(0);

    await expect(page.getByText(/constrained_trie=/i)).toBeVisible();
    if (body.results.length > 0) {
      expect(body.results[0].score_type).toBe("length_norm_logprob");
      expect(body.results[0].route).toBe("stair_constrained_trie");
      await page.locator("tbody tr").first().getByRole("button", { name: /^view$/i }).click();
      await expect(page.getByText(/hash_verified=true/i)).toBeVisible({ timeout: 15_000 });
    } else {
      await expect(page.getByText(/Abstained \(/i)).toBeVisible();
    }
  });
});
