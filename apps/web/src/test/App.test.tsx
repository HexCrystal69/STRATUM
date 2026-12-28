import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import App from "../App";

function renderApp(initialPath = "/") {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[initialPath]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("STRATUM Phase 01 UI (isolated component tests with mocked fetch)", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("redirects unauthenticated users to login screen", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          error: { code: "UNAUTHORIZED", message: "Authentication required.", correlation_id: "x" },
        }),
        { status: 401, headers: { "Content-Type": "application/json" } },
      ),
    );

    renderApp("/");
    expect(await screen.findByRole("heading", { name: /sign in to platform console/i })).toBeInTheDocument();
  });

  it("shows API error on failed login", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    fetchSpy.mockResolvedValueOnce(
      new Response(JSON.stringify({ error: { code: "UNAUTHORIZED", message: "Authentication required.", correlation_id: "1" } }), {
        status: 401,
        headers: { "Content-Type": "application/json" },
      }),
    );
    fetchSpy.mockResolvedValueOnce(
      new Response(JSON.stringify({ error: { code: "UNAUTHORIZED", message: "Invalid credentials.", correlation_id: "2" } }), {
        status: 401,
        headers: { "Content-Type": "application/json" },
      }),
    );

    const user = userEvent.setup();
    renderApp("/login");
    await user.type(await screen.findByLabelText(/username/i), "admin");
    await user.type(screen.getByLabelText(/password/i), "wrong-password");
    await user.click(screen.getByRole("button", { name: /sign in/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/invalid credentials/i);
  });

  it("renders dashboard readiness with model explicitly not configured", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v1/auth/me")) {
        return new Response(
          JSON.stringify({
            id: "00000000-0000-0000-0000-000000000001",
            username: "admin",
            global_role: "admin",
            repo_scopes: [],
            csrf_token: "test-csrf",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.includes("/health/ready")) {
        return new Response(
          JSON.stringify({
            status: "ready",
            checked_at: "2026-12-24T12:00:00Z",
            database: { ready: true, detail: "connected" },
            migrations: { ready: true, detail: "at_head:0001_phase01_foundation" },
            worker: { ready: true, detail: "active_workers:1" },
            model_availability: {
              available: false,
              status: "not_configured",
              detail: "Phase 01 platform-only deployment; no retrieval model configured.",
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(
        JSON.stringify({ items: [], total: 0, limit: 5, offset: 0 }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    });

    renderApp("/");
    expect(await screen.findByRole("heading", { name: /platform dashboard/i })).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText(/not configured/i)).toBeInTheDocument();
      expect(screen.getByText(/at_head:0001_phase01_foundation/i)).toBeInTheDocument();
    });
  });
});
