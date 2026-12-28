import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  ApiError,
  cancelJob,
  deleteRepository,
  enqueueConsolidation,
  enqueueDiagnosticJob,
  enqueueEvaluation,
  enqueueTrainingRun,
  executeRetrievalQuery,
  fetchDynamicMemoryStatus,
  fetchEvaluationDetail,
  fetchEvaluations,
  fetchJobs,
  fetchLiveness,
  fetchMe,
  fetchModelAudits,
  fetchModels,
  fetchReadiness,
  fetchRepositories,
  fetchRepositoryDetail,
  fetchRetrievalModes,
  fetchSnapshotDiff,
  fetchSnapshotStructure,
  fetchSnapshots,
  fetchSymbolEvidence,
  getCsrfToken,
  getEvaluationExportUrl,
  login,
  logout,
  promoteModel,
  registerRepository,
  retryJob,
  rollbackModel,
  setCsrfToken,
  syncRepository,
} from "../api/client";
import { ErrorAlert } from "../components/ErrorAlert";
import { StatusBadge } from "../components/StatusBadge";
import { AuthProvider, useAuth } from "../features/auth/AuthContext";

function jsonResp(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function AuthConsumerProbe() {
  const { user, loading, login: ctxLogin, logout: ctxLogout } = useAuth();
  if (loading) return <div>loading-auth</div>;
  return (
    <div>
      <span data-testid="auth-user">{user ? user.username : "anon"}</span>
      <button onClick={() => void ctxLogin({ username: "admin", password: "pw" })}>do-login</button>
      <button onClick={() => void ctxLogout()}>do-logout</button>
    </div>
  );
}

describe("Phase 11A — Critical Frontend First-Party Logic", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    setCsrfToken(null);
  });

  it("injects CSRF header only on mutating requests and clears on logout", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    fetchSpy.mockResolvedValueOnce(
      jsonResp({
        user: { id: "u1", username: "admin", global_role: "admin", repo_scopes: [] },
        csrf_token: "csrf-xyz",
        expires_at: "2026-12-28T00:00:00Z",
        auth_scheme: "cookie",
      }),
    );
    await login({ username: "admin", password: "secret" });
    expect(getCsrfToken()).toBe("csrf-xyz");

    fetchSpy.mockResolvedValueOnce(jsonResp({ items: [], total: 0, limit: 25, offset: 0 }));
    await fetchRepositories();
    const getInit = fetchSpy.mock.calls[1]?.[1];
    const getHeaders = new Headers(getInit?.headers);
    expect(getHeaders.get("X-STRATUM-CSRF")).toBeNull();

    fetchSpy.mockResolvedValueOnce(new Response(null, { status: 204 }));
    await logout();
    const postInit = fetchSpy.mock.calls[2]?.[1];
    const postHeaders = new Headers(postInit?.headers);
    expect(postHeaders.get("X-STRATUM-CSRF")).toBe("csrf-xyz");
    expect(getCsrfToken()).toBeNull();
  });

  it("parses structured ApiError envelopes and handles non-JSON failures", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    fetchSpy.mockResolvedValueOnce(
      jsonResp(
        {
          error: {
            code: "VERSION_CONFLICT",
            message: "Snapshot mismatch.",
            correlation_id: "corr-42",
          },
        },
        409,
      ),
    );
    await expect(fetchLiveness()).rejects.toMatchObject({
      name: "ApiError",
      status: 409,
      code: "VERSION_CONFLICT",
      message: "Snapshot mismatch.",
      correlationId: "corr-42",
    });

    fetchSpy.mockResolvedValueOnce(new Response("Bad Gateway", { status: 502 }));
    await expect(fetchLiveness()).rejects.toBeInstanceOf(ApiError);

    fetchSpy.mockResolvedValueOnce(new Response("<html>err</html>", { status: 503 }));
    await expect(fetchReadiness()).rejects.toMatchObject({
      code: "NON_JSON_RESPONSE",
    });

    fetchSpy.mockResolvedValueOnce(jsonResp({ status: "ready" }, 503));
    expect(await fetchReadiness()).toEqual({ status: "ready" });
  });

  it("covers repository, snapshot, diff, evidence, and job helpers with encoding", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async () => jsonResp({}));
    setCsrfToken("tok-1");

    await fetchMe();
    await registerRepository(
      {
        name: "r1",
        origin_url: "fixture://stratum-fixture-py",
        origin_kind: "local_fixture",
        commit_or_ref: "0".repeat(40),
        license_id: "Apache-2.0",
        allow_parametric_training: true,
      },
      "idem-1",
    );
    await fetchRepositoryDetail("repo/1");
    await syncRepository("repo/1", { commit_or_ref: "1".repeat(40) }, "idem-2");
    await fetchSnapshots("repo/1", 10, 5);
    await fetchSnapshotStructure("repo/1", "abc", 50, 0, {
      filePath: "pkg/a.py",
      parentSymbolVersionId: "sv1",
      rootsOnly: true,
    });
    await fetchSnapshotDiff("repo/1", "a", "b", {
      changeKind: "modified",
      includeUnchanged: true,
    });
    await fetchSymbolEvidence("repo/1", "a", "sv/1");
    await deleteRepository("repo/1", "my repo");
    await fetchJobs(10, 0, "queued");
    await retryJob("j/1");
    await enqueueDiagnosticJob({ simulated_steps: 2, note: "hi" }, "idem-3");
    await cancelJob("j/1");

    const urls = fetchSpy.mock.calls.map((c) => String(c[0]));
    expect(urls.some((u) => u.includes("repo%2F1"))).toBe(true);
    expect(urls.some((u) => u.includes("confirm_name=my%20repo"))).toBe(true);
    expect(urls.some((u) => u.includes("roots_only=true"))).toBe(true);
    expect(urls.some((u) => u.includes("change_kind=modified"))).toBe(true);
    expect(urls.some((u) => u.includes("status=queued"))).toBe(true);
  });

  it("covers retrieval abort signal, evaluations, exports, and model lifecycle helpers", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async () => jsonResp({}));
    const controller = new AbortController();
    setCsrfToken("tok-2");

    await fetchRetrievalModes();
    await executeRetrievalQuery(
      {
        repository_id: "r1",
        commit_sha: "0".repeat(40),
        query: "verify token",
        mode: "bm25",
        top_k: 5,
        allow_degraded: false,
      },
      controller.signal,
    );
    expect(fetchSpy.mock.calls[1]?.[1]?.signal).toBe(controller.signal);

    await fetchDynamicMemoryStatus("r1", "0".repeat(40));
    await fetchEvaluations(20, 0, {
      repositoryId: "r1",
      protocolId: "p1",
      mode: "bm25",
      split: "test",
      status: "succeeded",
      seed: 42,
    });
    await enqueueEvaluation(
      {
        repository_id: "r1",
        commit_sha: "0".repeat(40),
        protocol_id: "fixture_smoke_v1",
        mode: "bm25",
        top_k: 5,
        allow_degraded: false,
        seed: 42,
      },
      "idem-eval",
    );
    expect(getEvaluationExportUrl("run/1", "csv")).toBe(
      "/api/v1/evaluations/run%2F1/export?format=csv",
    );
    await fetchEvaluationDetail("run/1");
    await fetchModels("r1");
    await fetchModels();
    await fetchModelAudits("r1", 20);
    await fetchModelAudits();
    await promoteModel("ckpt/1", {
      repository_id: "r1",
      namespace_key: "default",
      expected_epoch: 0,
      anchor_key: "anchor_v1",
      checksum_verified: true,
      compatibility_match: true,
      published_violations: 0,
      parent_val_retention_r1: 0.5,
      candidate_val_retention_r1: 0.5,
      parent_val_acquisition_r1: 0.5,
      candidate_val_acquisition_r1: 0.5,
      val_retention_n: 5,
      val_acquisition_n: 5,
      router_policy_version: "router_policy_v1",
      reason: "gate passed",
    });
    await rollbackModel("ckpt/1", {
      repository_id: "r1",
      namespace_key: "default",
      expected_epoch: 1,
      reason: "regression",
    });
    await enqueueTrainingRun(
      {
        repository_id: "r1",
        parent_checkpoint_key: "cpu_fixture_c0_anchor_v1",
        protocol_addendum_id: "stratum_eval_v1_addendum_p07",
        max_examples: 8,
        max_steps: 4,
        seed: 42,
      },
      "idem-tr",
    );
    await enqueueConsolidation(
      {
        repository_id: "r1",
        parent_checkpoint_key: "cpu_fixture_c0_anchor_v1",
        replay_max_examples: 8,
        replay_max_tokens: 2048,
        seed: 42,
      },
      "idem-co",
    );

    expect(fetchSpy.mock.calls.length).toBeGreaterThanOrEqual(14);
  });

  it("handles AuthContext login, logout, non-401 failure, and missing provider guard", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    fetchSpy.mockRejectedValueOnce(new Error("network down"));
    fetchSpy.mockResolvedValueOnce(
      jsonResp({
        user: { id: "u1", username: "admin", global_role: "admin", repo_scopes: [] },
        csrf_token: "csrf-ctx",
        expires_at: "2026-12-28T00:00:00Z",
        auth_scheme: "cookie",
      }),
    );
    fetchSpy.mockResolvedValueOnce(new Response(null, { status: 204 }));

    const user = userEvent.setup();
    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <AuthProvider>
          <AuthConsumerProbe />
        </AuthProvider>
      </QueryClientProvider>,
    );

    await waitFor(() => expect(screen.getByTestId("auth-user")).toHaveTextContent("anon"));
    await user.click(screen.getByRole("button", { name: "do-login" }));
    await waitFor(() => expect(screen.getByTestId("auth-user")).toHaveTextContent("admin"));
    expect(getCsrfToken()).toBe("csrf-ctx");
    await user.click(screen.getByRole("button", { name: "do-logout" }));
    await waitFor(() => expect(screen.getByTestId("auth-user")).toHaveTextContent("anon"));
    expect(getCsrfToken()).toBeNull();

    const errSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(() => render(<AuthConsumerProbe />)).toThrow(/AuthProvider/);
    errSpy.mockRestore();
  });

  it("renders ErrorAlert and StatusBadge text safely without HTML injection", () => {
    const xssPayload = "<img src=x onerror=alert(1)>";
    render(
      <>
        <ErrorAlert code="BAD_INPUT" message={xssPayload} />
        <StatusBadge variant="ok">ready</StatusBadge>
      </>,
    );
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("[BAD_INPUT]");
    expect(alert).toHaveTextContent(xssPayload);
    expect(alert.querySelector("img")).toBeNull();
    expect(screen.getByText("ready")).toHaveClass("badge-ok");
  });
});
