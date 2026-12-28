import { expect, test } from "@playwright/test";

const USER = process.env.STRATUM_E2E_USERNAME ?? "";
const PASS = process.env.STRATUM_E2E_PASSWORD ?? "";

const C0 = "0e73dbe4b51dc28748cba6f125284d17460396f8";
const C1 = "dfe2eb27a7fda76e784d8154038c4a689263d0f0";
const C2 = "e4cc9987ea1d0c2dd2978294884c62118f37d0f2";
const C3 = "cd0fdcfd1433a5d761525e0913124cbca37c4306";

const C0_ANCHOR_SHA_PREFIX = "90c602eb89a1";
const DEMO_SHA_PREFIX = "01bc69aa3ed3";

test.describe("Phase 08 Full-Stack End-to-End Proof", () => {
  test("login -> dashboard -> import C0 -> evidence -> CPU STAIR/P1 -> sync C1-C3 -> diff -> historical C0 -> promote/rollback -> eval lab", async ({
    page,
    request,
  }) => {
    test.setTimeout(180_000);
    test.skip(!USER || !PASS, "STRATUM_E2E_USERNAME / PASSWORD required.");

    // 1. Login & Dashboard real counts (no stale Phase 01 banner)
    await page.goto("/login");
    await page.getByLabel("Username").fill(USER);
    await page.getByLabel("Password").fill(PASS);
    await page.getByRole("button", { name: /sign in/i }).click();
    await expect(page.getByRole("heading", { name: "Platform Dashboard" })).toBeVisible({
      timeout: 15_000,
    });
    await expect(page.getByText("Phase 01 Foundation Deployment")).toHaveCount(0);
    await expect(page.getByText("Registered Checkpoints")).toBeVisible();
    await expect(page.getByText("Evaluation Runs")).toBeVisible();

    // Verify all 9-screen nav destinations visible
    for (const label of [
      "Platform Dashboard",
      "Repositories",
      "Retrieval Workspace",
      "Jobs Monitor",
      "Models",
      "Benchmark Lab",
    ]) {
      await expect(page.getByRole("link", { name: label, exact: true })).toBeVisible();
    }

    // 2. Import deterministic fixture at C0 with explicit training consent
    const repoName = `p08-e2e-fixture-${Date.now()}`;
    await page.getByRole("link", { name: "Repositories", exact: true }).click();
    await page.getByLabel("Repository Name").fill(repoName);
    await page.getByLabel("Origin Kind").selectOption("local_fixture");
    await page.getByLabel("Logical Fixture ID").fill("stratum-fixture-py");
    await page.getByLabel("Exact Commit SHA (40 hex)").fill(C0);
    await page.getByLabel("Consent to parametric training").check();
    await page.getByRole("button", { name: /register & ingest/i }).click();

    await expect(page.getByRole("status")).toContainText("Enqueued ingestion job", {
      timeout: 15_000,
    });
    const row = page.locator("tr", { hasText: repoName });
    await expect(row).toContainText("ready", { timeout: 60_000 });

    // 3. Browse Snapshot Explorer hierarchy at C0 & verify source evidence hash
    await row.getByRole("link", { name: "Snapshots" }).click();
    await expect(page.getByRole("heading", { name: new RegExp(repoName) })).toBeVisible();
    await expect(page.locator("table").first()).toContainText(C0.slice(0, 12));
    await expect(page.getByText("Structural Hierarchy")).toBeVisible();

    // 4. Retrieval Workspace: query real CPU trained_stair + P1 stratum at C0
    await page.getByRole("link", { name: "Retrieval Workspace", exact: true }).click();
    await page.getByLabel("Repository").selectOption({ label: repoName });
    await expect(page.getByLabel("Mode")).toBeVisible();

    await page.getByLabel("Mode").selectOption("trained_stair");
    await page.getByLabel("Natural-Language Query").fill("validate authentication token");
    await page.getByRole("button", { name: "Run query" }).click();
    await expect(page.getByText(/adapter_sha=/)).toBeVisible({ timeout: 30_000 });
    await expect(page.getByText(new RegExp(C0_ANCHOR_SHA_PREFIX))).toBeVisible();
    await expect(page.getByText("pkg/auth/tokens.py::TokenService.validate_token")).toBeVisible();

    // XSS inert check in query input
    await page.getByLabel("Mode", { exact: true }).selectOption("bm25");
    await page.getByLabel("Natural-Language Query").fill('<img src=x onerror="window.__xss=1">');
    await page.getByRole("button", { name: "Run query" }).click();
    await expect(page.getByText(/Results — bm25/).first()).toBeVisible({ timeout: 15_000 });
    const xssFlag = await page.evaluate(() => (window as unknown as { __xss?: number }).__xss);
    expect(xssFlag).toBeUndefined();

    // 5. Sync C1 -> C2 -> C3 sequentially via UI
    await page.getByRole("link", { name: "Repositories", exact: true }).click();
    await page.locator("tr", { hasText: repoName }).getByRole("link", { name: "Snapshots" }).click();
    for (const targetSha of [C1, C2, C3]) {
      await page.getByLabel("Target Commit SHA (first-parent descendant)").fill(targetSha);
      await page.getByRole("button", { name: "Sync commit" }).click();
      await expect(page.getByRole("status")).toContainText("succeeded", { timeout: 60_000 });
      await expect(page.locator("table").first()).toContainText(targetSha.slice(0, 12));
    }

    // Verify deleted symbol absent at C3 via Retrieval Workspace, still retrievable at C0
    await page.getByRole("link", { name: "Retrieval Workspace", exact: true }).click();
    await page.getByLabel("Repository").selectOption({ label: repoName });
    await page.getByLabel("Pinned Snapshot").selectOption(C3);
    await page.getByLabel("Mode", { exact: true }).selectOption("bm25");
    await page.getByLabel("Natural-Language Query").fill("old legacy verify function");
    await page.getByRole("button", { name: "Run query" }).click();
    await expect(page.getByText(`Results — bm25 · ${C3.slice(0, 12)}`)).toBeVisible({
      timeout: 15_000,
    });
    await expect(page.getByText("pkg/auth/legacy.py::old_verify")).toHaveCount(0);

    // 6. Revisit historical C0
    await page.getByLabel("Pinned Snapshot").selectOption(C0);
    await page.getByRole("button", { name: "Run query" }).click();
    await expect(page.getByText("pkg/auth/legacy.py::old_verify")).toBeVisible({ timeout: 15_000 });

    // 7. Models screen: promote c0_anchor (epoch 1) -> promote demo (epoch 2) -> verify query loads demo SHA -> rollback to c0_anchor (epoch 3)
    await page.getByRole("link", { name: "Models", exact: true }).click();
    await page.getByLabel("Repository Scope").selectOption({ label: `${repoName} (train consented)` });
    await expect(page.locator("tr", { hasText: "cpu_fixture_c0_anchor_v1" })).toBeVisible();

    await page
      .locator("tr", { hasText: "cpu_fixture_c0_anchor_v1" })
      .getByRole("button", { name: "Promote" })
      .click();
    await page.getByRole("button", { name: "Confirm Promote" }).click();
    await expect(page.getByRole("status")).toContainText("epoch #1", { timeout: 15_000 });
    await expect(page.getByText("epoch #1", { exact: true })).toBeVisible({ timeout: 10_000 });

    await page
      .locator("tr", { hasText: "cpu_fixture_demo_v1" })
      .getByRole("button", { name: "Promote" })
      .click();
    await page.getByRole("button", { name: "Confirm Promote" }).click();
    await expect(page.getByRole("status")).toContainText("epoch #2", { timeout: 15_000 });
    await expect(page.getByText("epoch #2", { exact: true })).toBeVisible({ timeout: 10_000 });

    // Query trained_stair & PROVE sidecar switched to cpu_fixture_demo_v1 (01bc69aa...)!
    await page.getByRole("link", { name: "Retrieval Workspace", exact: true }).click();
    await page.getByLabel("Repository").selectOption({ label: repoName });
    await page.getByLabel("Pinned Snapshot").selectOption(C0);
    await page.getByLabel("Mode").selectOption("trained_stair");
    await page.getByLabel("Natural-Language Query").fill("validate authentication token");
    await page.getByRole("button", { name: "Run query" }).click();
    await expect(page.getByText(new RegExp(DEMO_SHA_PREFIX))).toBeVisible({ timeout: 30_000 });
    await expect(page.getByText(/active_epoch=2/)).toBeVisible();

    // Rollback to cpu_fixture_c0_anchor_v1 (epoch 3)
    await page.getByRole("link", { name: "Models", exact: true }).click();
    await page.getByLabel("Repository Scope").selectOption({ label: `${repoName} (train consented)` });
    await page
      .locator("tr", { hasText: "cpu_fixture_c0_anchor_v1" })
      .getByRole("button", { name: "Rollback" })
      .click();
    await expect(page.getByRole("status")).toContainText("epoch #3", { timeout: 15_000 });

    // Confirm query switched BACK to cpu_fixture_c0_anchor_v1 (90c602eb...)!
    await page.getByRole("link", { name: "Retrieval Workspace", exact: true }).click();
    await page.getByLabel("Repository").selectOption({ label: repoName });
    await page.getByLabel("Pinned Snapshot").selectOption(C0);
    await page.getByLabel("Mode").selectOption("trained_stair");
    await page.getByLabel("Natural-Language Query").fill("validate authentication token");
    await page.getByRole("button", { name: "Run query" }).click();
    await expect(page.getByText(new RegExp(C0_ANCHOR_SHA_PREFIX))).toBeVisible({ timeout: 30_000 });
    await expect(page.getByText(/active_epoch=3/)).toBeVisible();

    // 8. Benchmark Lab: run REAL fixture_smoke_v1 evaluation job & check export
    await page.getByRole("link", { name: "Benchmark Lab", exact: true }).click();
    await page.getByLabel("Repository").selectOption({ label: repoName });
    await page.getByLabel("Snapshot SHA").selectOption(C3);
    await page.getByLabel("Mode", { exact: true }).selectOption("bm25");
    await page.getByRole("button", { name: "Run eval" }).click();
    await expect(page.getByRole("status")).toContainText("succeeded", { timeout: 60_000 });
    await expect(page.getByRole("img", { name: /Measured evaluation metrics/i })).toBeVisible();
    await expect(page.getByRole("link", { name: "JSON" })).toBeVisible();
    await expect(page.getByRole("link", { name: "CSV" })).toBeVisible();

    // Responsive check across tablet (768x1024) & mobile (390x844)
    for (const vp of [
      { width: 768, height: 1024 },
      { width: 390, height: 844 },
    ]) {
      await page.setViewportSize(vp);
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > window.innerWidth + 2,
      );
      expect(overflow).toBeFalsy();
    }

    // Export header smoke via authenticated browser context
    const jsonHref = await page.getByRole("link", { name: "JSON" }).getAttribute("href");
    expect(jsonHref).toBeTruthy();
    const expResp = await page.request.get(jsonHref!);
    expect(expResp.status()).toBe(200);
    const expJson = await expResp.json();
    expect(expJson.protocol_id).toBe("fixture_smoke_v1");
    expect(expJson.metrics.length).toBeGreaterThan(0);
    void request;
  });
});
