import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Cpu, Database, GitBranch, RefreshCw, Server } from "lucide-react";
import {
  fetchEvaluations,
  fetchJobs,
  fetchModels,
  fetchReadiness,
  fetchRepositories,
  fetchRetrievalModes,
} from "../../api/client";
import { StatusBadge } from "../../components/StatusBadge";
import { ErrorAlert } from "../../components/ErrorAlert";

export function DashboardPage() {
  const readiness = useQuery({
    queryKey: ["health", "ready"],
    queryFn: fetchReadiness,
    refetchInterval: 10_000,
  });

  const repos = useQuery({
    queryKey: ["repositories", 5, 0],
    queryFn: () => fetchRepositories(5, 0),
  });

  const jobs = useQuery({
    queryKey: ["jobs", 5, 0],
    queryFn: () => fetchJobs(5, 0),
  });

  const models = useQuery({
    queryKey: ["models-overview", ""],
    queryFn: () => fetchModels(),
  });

  const evals = useQuery({
    queryKey: ["evaluations-count"],
    queryFn: () => fetchEvaluations(5, 0),
  });

  const modes = useQuery({
    queryKey: ["retrieval-modes"],
    queryFn: fetchRetrievalModes,
  });

  const ready = readiness.data;
  const readyModeCount = (modes.data?.modes ?? []).filter((m) => m.available).length;
  const totalModeCount = (modes.data?.modes ?? []).length;

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Platform Dashboard</h1>
          <p className="muted" style={{ margin: "4px 0 0" }}>
            Live service readiness, authorized catalog counts, and model/evaluation state from
            FastAPI and PostgreSQL.
          </p>
        </div>
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => {
            void readiness.refetch();
            void repos.refetch();
            void jobs.refetch();
            void models.refetch();
            void evals.refetch();
            void modes.refetch();
          }}
          disabled={readiness.isFetching}
        >
          <RefreshCw size={15} aria-hidden="true" />
          <span>{readiness.isFetching ? "Checking…" : "Refresh status"}</span>
        </button>
      </div>

      {readiness.isError ? (
        <ErrorAlert
          code="API_UNREACHABLE"
          message="Could not fetch /health/ready from the backend API."
        />
      ) : null}

      <div className="grid-cards">
        <div className="card">
          <div className="card-title">
            <span>Database (PostgreSQL)</span>
            <Database size={16} aria-hidden="true" />
          </div>
          <div className="card-value">
            {ready ? (
              <StatusBadge variant={ready.database.ready ? "ok" : "err"}>
                {ready.database.ready ? "Connected" : "Unavailable"}
              </StatusBadge>
            ) : (
              <StatusBadge variant="neutral">Checking…</StatusBadge>
            )}
          </div>
          <div className="subtle mono">{ready?.database.detail ?? "—"}</div>
        </div>

        <div className="card">
          <div className="card-title">
            <span>Migrations (Alembic)</span>
            <GitBranch size={16} aria-hidden="true" />
          </div>
          <div className="card-value">
            {ready ? (
              <StatusBadge variant={ready.migrations.ready ? "ok" : "err"}>
                {ready.migrations.ready ? "At Head" : "Mismatch"}
              </StatusBadge>
            ) : (
              <StatusBadge variant="neutral">Checking…</StatusBadge>
            )}
          </div>
          <div className="subtle mono">{ready?.migrations.detail ?? "—"}</div>
        </div>

        <div className="card">
          <div className="card-title">
            <span>Background Worker</span>
            <Server size={16} aria-hidden="true" />
          </div>
          <div className="card-value">
            {ready ? (
              <StatusBadge variant={ready.worker.ready ? "ok" : "err"}>
                {ready.worker.ready ? "Alive" : "No Heartbeat"}
              </StatusBadge>
            ) : (
              <StatusBadge variant="neutral">Checking…</StatusBadge>
            )}
          </div>
          <div className="subtle mono">{ready?.worker.detail ?? "—"}</div>
        </div>

        <div className="card">
          <div className="card-title">
            <span>Retrieval Runtime</span>
            <Cpu size={16} aria-hidden="true" />
          </div>
          <div className="card-value">
            {modes.data && readyModeCount > 2 ? (
              <StatusBadge variant="ok">
                {readyModeCount}/{totalModeCount} Modes Live
              </StatusBadge>
            ) : ready ? (
              <StatusBadge variant={ready.model_availability.available ? "ok" : "warn"}>
                {ready.model_availability.status === "not_configured"
                  ? "Not Configured"
                  : ready.model_availability.available
                    ? "Ready"
                    : "Unavailable"}
              </StatusBadge>
            ) : (
              <StatusBadge variant="neutral">Checking…</StatusBadge>
            )}
          </div>
          <div className="subtle">
            {modes.data
              ? `${readyModeCount}/${totalModeCount} retrieval modes live (service status only).`
              : ready?.model_availability.detail ?? "—"}
          </div>
        </div>
      </div>

      <div
        className="grid-cards"
        style={{ gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", marginTop: 18 }}
      >
        <div className="card">
          <div className="card-title">
            <span>Authorized Repositories</span>
          </div>
          <div className="card-value">
            {repos.isLoading ? "…" : repos.isError ? "Error" : repos.data?.total ?? 0}
          </div>
          <div className="subtle">
            <Link to="/repositories">Open Repository Manager →</Link>
          </div>
        </div>

        <div className="card">
          <div className="card-title">
            <span>Recorded Jobs</span>
          </div>
          <div className="card-value">
            {jobs.isLoading ? "…" : jobs.isError ? "Error" : jobs.data?.total ?? 0}
          </div>
          <div className="subtle">
            <Link to="/jobs">Open Jobs Monitor →</Link>
          </div>
        </div>

        <div className="card">
          <div className="card-title">
            <span>Registered Checkpoints</span>
          </div>
          <div className="card-value">
            {models.isLoading ? "…" : models.isError ? "Error" : models.data?.total ?? 0}
          </div>
          <div className="subtle">
            <Link to="/models">Open Model Management →</Link>
          </div>
        </div>

        <div className="card">
          <div className="card-title">
            <span>Evaluation Runs</span>
          </div>
          <div className="card-value">
            {evals.isLoading ? "…" : evals.isError ? "Error" : evals.data?.total ?? 0}
          </div>
          <div className="subtle">
            <Link to="/benchmarks">Open Benchmark Lab →</Link>
          </div>
        </div>
      </div>
    </div>
  );
}
