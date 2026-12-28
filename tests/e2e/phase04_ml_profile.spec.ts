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

test.describe("STRATUM Phase 04B Full-Stack Live ML Profile E2E", () => {
  test("real browser -> nginx -> Docker FastAPI -> loopback GPU ML sidecar for B2, B3, B4, B5", async ({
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

    // All 5 Phase 04 baselines ready; B6 (STAIR) and P1 (STRATUM) MUST remain not_implemented
    for (const label of [
      "B1 · bm25",
      "B2 · dense",
      "B3 · hybrid",
      "B4 · dsi",
      "B5 · zero_shot_structural",
    ]) {
      await expect(page.getByText(label, { exact: true })).toBeVisible();
    }
    await expect(page.getByText("B6 · trained_stair", { exact: true })).toBeVisible();
    await expect(page.getByText("not_implemented").first()).toBeVisible();

    // Wait for auto-selected pluggy repository & exact snapshot SHA
    await expect(page.getByLabel(/pinned snapshot/i)).toHaveValue(/^[0-9a-f]{40}$/, {
      timeout: 10_000,
    });
    const queryText = "Register a plugin and return its name";
    await page.getByLabel(/natural-language query/i).fill(queryText);

    // 1. B2 DENSE — real BAAI/bge-small-en-v1.5 + FAISS + verified SHA-256 evidence
    await page.getByLabel(/^mode$/i).selectOption("dense");
    const [denseResp] = await Promise.all([
      page.waitForResponse(
        (r) => r.url().includes("/api/v1/retrieval/query") && r.request().method() === "POST"
      ),
      page.getByRole("button", { name: /run query/i }).click(),
    ]);
    expect(denseResp.status()).toBe(200);
    const denseJson = await denseResp.json();
    expect(denseJson.mode).toBe("dense");
    expect(denseJson.model_id).toBe("BAAI/bge-small-en-v1.5");
    expect(denseJson.results.length).toBeGreaterThan(0);
    expect(denseJson.trace.served_by).toBe("local_ml_sidecar");
    await expect(page.getByText(/BAAI\/bge-small-en-v1\.5@5c38ec7c40/)).toBeVisible();
    await expect(page.locator("tbody").getByText(/PluginManager\.register/i).first()).toBeVisible();
    await page.locator("tbody tr").first().getByRole("button", { name: /^view$/i }).click();
    await expect(page.getByText(/hash_verified=true/i)).toBeVisible({ timeout: 15_000 });

    // 2. B3 HYBRID RRF — real BM25 + FAISS fusion
    await page.getByLabel(/^mode$/i).selectOption("hybrid");
    const [hybResp] = await Promise.all([
      page.waitForResponse(
        (r) => r.url().includes("/api/v1/retrieval/query") && r.request().method() === "POST"
      ),
      page.getByRole("button", { name: /run query/i }).click(),
    ]);
    expect(hybResp.status()).toBe(200);
    const hybJson = await hybResp.json();
    expect(hybJson.mode).toBe("hybrid");
    expect(hybJson.model_id).toBe("BAAI/bge-small-en-v1.5");
    expect(hybJson.trace.fusion).toBe("rrf_k0_60");
    expect(hybJson.results.length).toBeGreaterThan(0);
    await expect(page.locator("tbody").getByText(/PluginManager\.register/i).first()).toBeVisible();

    // 3. B4 DSI — real loaded dsi_lineage_indexed_seed42 LoRA checkpoint (valid hit OR honest abstention)
    await page.getByLabel(/^mode$/i).selectOption("dsi");
    const [dsiResp] = await Promise.all([
      page.waitForResponse(
        (r) => r.url().includes("/api/v1/retrieval/query") && r.request().method() === "POST"
      ),
      page.getByRole("button", { name: /run query/i }).click(),
    ]);
    expect(dsiResp.status()).toBe(200);
    const dsiJson = await dsiResp.json();
    expect(dsiJson.mode).toBe("dsi");
    expect(dsiJson.model_id).toBe("Qwen/Qwen2.5-Coder-1.5B-Instruct");
    expect(dsiJson.trace.variant).toBe("dsi_lineage_indexed_seed42");
    expect(dsiJson.trace.served_by).toBe("local_ml_sidecar");
    await expect(page.getByText(/Qwen\/Qwen2\.5-Coder-1\.5B-Instruct@2e1fd397ee/)).toBeVisible();
    if (dsiJson.abstained) {
      await expect(page.getByRole("status").getByText(/abstained/i)).toBeVisible();
    } else {
      await expect(page.locator("tbody").getByText(/verified/i).first()).toBeVisible();
    }

    // 4. B5 ZERO-SHOT STRUCTURAL — real base Qwen2.5-Coder-1.5B-Instruct + post-validation
    await page.getByLabel(/^mode$/i).selectOption("zero_shot_structural");
    const [b5Resp] = await Promise.all([
      page.waitForResponse(
        (r) => r.url().includes("/api/v1/retrieval/query") && r.request().method() === "POST"
      ),
      page.getByRole("button", { name: /run query/i }).click(),
    ]);
    expect(b5Resp.status()).toBe(200);
    const b5Json = await b5Resp.json();
    expect(b5Json.mode).toBe("zero_shot_structural");
    expect(b5Json.model_id).toBe("Qwen/Qwen2.5-Coder-1.5B-Instruct");
    expect(b5Json.trace.served_by).toBe("local_ml_sidecar");
    expect(b5Json.trace.max_ctx_symbols).toBe(120);
    await expect(page.getByText(/Qwen\/Qwen2\.5-Coder-1\.5B-Instruct@2e1fd397ee/)).toBeVisible();
    if (b5Json.abstained) {
      await expect(page.getByRole("status").getByText(/abstained/i)).toBeVisible();
    } else {
      await expect(page.locator("tbody").getByText(/verified/i).first()).toBeVisible();
    }

    // 5. B6 STAIR must STILL return honest UNSUPPORTED_MODE (never fake-implemented)
    await page.getByLabel(/^mode$/i).selectOption("trained_stair");
    await page.getByRole("button", { name: /run query/i }).click();
    await expect(page.getByText(/UNSUPPORTED_MODE/i)).toBeVisible({ timeout: 10_000 });

    // Logout
    await ensureNavOpen(page);
    await page.getByRole("button", { name: /sign out/i }).click();
    await expect(page.getByRole("heading", { name: /sign in to platform console/i })).toBeVisible();
  });
});
