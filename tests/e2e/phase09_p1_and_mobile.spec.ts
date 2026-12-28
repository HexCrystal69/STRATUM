import { expect, test } from "@playwright/test";

const USER = process.env.STRATUM_E2E_USERNAME ?? "";
const PASS = process.env.STRATUM_E2E_PASSWORD ?? "";

const C0 = "0e73dbe4b51dc28748cba6f125284d17460396f8";
const C1 = "dfe2eb27a7fda76e784d8154038c4a689263d0f0";
const C2 = "e4cc9987ea1d0c2dd2978294884c62118f37d0f2";
const C3 = "cd0fdcfd1433a5d761525e0913124cbca37c4306";

const C0_ANCHOR_SHA_PREFIX = "90c602eb89a1";

test.describe("Phase 09 Prerequisite Closure — Live Fixture P1 (stratum) & Interactive Mobile E2E", () => {
  test("desktop: stratum (P1) across C0 -> C1 -> C2 -> C3 (changed/new/deleted/historical)", async ({
    page,
  }) => {
    test.setTimeout(180_000);
    test.skip(!USER || !PASS, "STRATUM_E2E_USERNAME / PASSWORD required.");

    await page.goto("/login");
    await page.getByLabel("Username").fill(USER);
    await page.getByLabel("Password").fill(PASS);
    await page.getByRole("button", { name: /sign in/i }).click();
    await expect(page.getByRole("heading", { name: "Platform Dashboard" })).toBeVisible({
      timeout: 15_000,
    });

    const repoName = `p09-p1-fixture-${Date.now()}`;
    await page.getByRole("link", { name: "Repositories", exact: true }).click();
    await page.getByLabel("Repository Name").fill(repoName);
    await page.getByLabel("Origin Kind").selectOption("local_fixture");
    await page.getByLabel("Logical Fixture ID").fill("stratum-fixture-py");
    await page.getByLabel("Exact Commit SHA (40 hex)").fill(C0);
    await page.getByLabel("Consent to parametric training").check();
    await page.getByRole("button", { name: /register & ingest/i }).click();
    const row = page.locator("tr", { hasText: repoName });
    await expect(row).toContainText("ready", { timeout: 60_000 });

    // Promote CPU anchor tuple so active_model_tuples is pinned
    await page.getByRole("link", { name: "Models", exact: true }).click();
    await page.getByLabel("Repository Scope").selectOption({ label: `${repoName} (train consented)` });
    await page
      .locator("tr", { hasText: "cpu_fixture_c0_anchor_v1" })
      .getByRole("button", { name: "Promote" })
      .click();
    await page.getByRole("button", { name: "Confirm Promote" }).click();
    await expect(page.getByRole("status")).toContainText("epoch #1", { timeout: 15_000 });

    // Sync C1 -> C2 -> C3 sequentially (wait for EACH commit row in table, not stale status text)
    await page.getByRole("link", { name: "Repositories", exact: true }).click();
    await page.locator("tr", { hasText: repoName }).getByRole("link", { name: "Snapshots" }).click();
    for (const targetSha of [C1, C2, C3]) {
      await page.getByLabel("Target Commit SHA (first-parent descendant)").fill(targetSha);
      await page.getByRole("button", { name: "Sync commit" }).click();
      await expect(page.locator("table").first()).toContainText(targetSha.slice(0, 12), {
        timeout: 60_000,
      });
    }

    // Query live stratum (P1) mode at C3 (current evolved state)
    await page.getByRole("link", { name: "Retrieval Workspace", exact: true }).click();
    await page.getByLabel("Repository").selectOption({ label: repoName });
    await page.getByLabel("Pinned Snapshot").selectOption(C3);
    await page.getByLabel("Mode").selectOption("stratum");
    await page.getByLabel("Natural-Language Query").fill("validate authentication token");
    await page.getByRole("button", { name: "Run query" }).click();
    await expect(page.getByText(/p1_action=/)).toBeVisible({ timeout: 30_000 });
    await expect(page.getByText(new RegExp(C0_ANCHOR_SHA_PREFIX))).toBeVisible();
    await expect(page.getByText("pkg/auth/legacy.py::old_verify")).toHaveCount(0);

    // Query live stratum (P1) at historical C0
    await page.getByLabel("Pinned Snapshot").selectOption(C0);
    await page.getByLabel("Natural-Language Query").fill("old legacy verify function");
    await page.getByRole("button", { name: "Run query" }).click();
    await expect(page.getByText(/p1_action=/)).toBeVisible({ timeout: 30_000 });
    await expect(page.getByText(`Results — stratum · ${C0.slice(0, 12)}`)).toBeVisible();
  });

  test("mobile (390x844): interactive tap-through login -> dashboard -> search -> snapshot", async ({
    browser,
  }) => {
    test.setTimeout(120_000);
    test.skip(!USER || !PASS, "STRATUM_E2E_USERNAME / PASSWORD required.");

    const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true });
    const page = await ctx.newPage();

    await page.goto("/login");
    await page.getByLabel("Username").tap();
    await page.getByLabel("Username").fill(USER);
    await page.getByLabel("Password").tap();
    await page.getByLabel("Password").fill(PASS);
    await page.getByRole("button", { name: /sign in/i }).tap();
    await expect(page.getByRole("heading", { name: "Platform Dashboard" })).toBeVisible({
      timeout: 15_000,
    });

    // Tap mobile hamburger drawer if visible, then tap Retrieval Workspace
    const openNav = page.getByRole("button", { name: "Open navigation" });
    if (await openNav.isVisible()) {
      await openNav.tap();
    }
    await page.getByRole("link", { name: "Retrieval Workspace", exact: true }).tap();
    await expect(page.getByLabel("Natural-Language Query")).toBeVisible();
    const overflowSearch = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth + 2,
    );
    expect(overflowSearch).toBeFalsy();

    // Select the first ingested repository option & execute live query
    await page.getByLabel("Repository").selectOption({ index: 1 });
    await page.getByLabel("Mode").selectOption("bm25");
    await page.getByLabel("Natural-Language Query").tap();
    await page.getByLabel("Natural-Language Query").fill("validate authentication token");
    await page.getByRole("button", { name: "Run query" }).tap();
    await expect(page.getByText(/Results —/).first()).toBeVisible({ timeout: 30_000 });

    // Interactive nav tap to Repositories & Benchmark Lab
    if (await openNav.isVisible()) {
      await openNav.tap();
    }
    await page.getByRole("link", { name: "Repositories", exact: true }).tap();
    await expect(page.getByRole("heading", { name: /repositories/i })).toBeVisible();
    if (await openNav.isVisible()) {
      await openNav.tap();
    }
    await page.getByRole("link", { name: "Benchmark Lab", exact: true }).tap();
    await expect(page.getByRole("heading", { name: /benchmark/i })).toBeVisible();
    const overflowBench = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth + 2,
    );
    expect(overflowBench).toBeFalsy();

    await ctx.close();
  });
});
