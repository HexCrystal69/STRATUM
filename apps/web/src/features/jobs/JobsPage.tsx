import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Play, RefreshCw, RotateCcw, Square } from "lucide-react";
import {
  ApiError,
  cancelJob,
  enqueueDiagnosticJob,
  fetchJobs,
  retryJob,
  type JobResponse,
} from "../../api/client";
import { ErrorAlert } from "../../components/ErrorAlert";
import { StatusBadge } from "../../components/StatusBadge";

function statusVariant(status: string): "ok" | "warn" | "err" | "neutral" {
  switch (status) {
    case "succeeded":
      return "ok";
    case "running":
    case "queued":
      return "warn";
    case "failed":
      return "err";
    default:
      return "neutral";
  }
}

function isActiveJob(job: JobResponse): boolean {
  return job.status === "queued" || job.status === "running";
}

export function JobsPage() {
  const queryClient = useQueryClient();
  const [note, setNote] = useState("");
  const [steps, setSteps] = useState(2);
  const [statusFilter, setStatusFilter] = useState("");
  const [actionError, setActionError] = useState<{ message: string; code?: string } | null>(null);

  const jobsQuery = useQuery({
    queryKey: ["jobs", 25, 0, statusFilter],
    queryFn: () => fetchJobs(25, 0, statusFilter || undefined),
    // Bounded polling: poll every 1.5s only while active jobs exist
    refetchInterval: (query) => {
      const items = query.state.data?.items ?? [];
      return items.some(isActiveJob) ? 1500 : false;
    },
  });

  const enqueueMutation = useMutation({
    mutationFn: () =>
      enqueueDiagnosticJob({
        note: note.trim() || null,
        simulated_steps: steps,
      }),
    onSuccess: () => {
      setNote("");
      setActionError(null);
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    },
    onError: (err) => {
      if (err instanceof ApiError) {
        setActionError({ message: err.message, code: err.code });
      } else {
        setActionError({ message: "Failed to enqueue diagnostic job." });
      }
    },
  });

  const cancelMutation = useMutation({
    mutationFn: (jobId: string) => cancelJob(jobId),
    onSuccess: () => {
      setActionError(null);
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    },
    onError: (err) => {
      if (err instanceof ApiError) {
        setActionError({ message: err.message, code: err.code });
      } else {
        setActionError({ message: "Failed to cancel job." });
      }
    },
  });

  const retryMutation = useMutation({
    mutationFn: (jobId: string) => retryJob(jobId),
    onSuccess: () => {
      setActionError(null);
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    },
    onError: (err) => {
      if (err instanceof ApiError) {
        setActionError({ message: err.message, code: err.code });
      } else {
        setActionError({ message: "Failed to retry job." });
      }
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    enqueueMutation.mutate();
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Jobs Monitor</h1>
          <p className="muted" style={{ margin: "4px 0 0" }}>
            Durable PostgreSQL-backed job queue consumed asynchronously by the Python worker.
          </p>
        </div>
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => void jobsQuery.refetch()}
          disabled={jobsQuery.isFetching}
        >
          <RefreshCw size={15} aria-hidden="true" />
          <span>Refresh</span>
        </button>
      </div>

      <div className="card" style={{ marginBottom: 18 }}>
        <div className="card-title">
          <span>Run Platform Diagnostic Job</span>
          <StatusBadge variant="neutral">platform_diagnostic</StatusBadge>
        </div>
        <p className="subtle" style={{ marginTop: 0, marginBottom: 14 }}>
          Executes a bounded, safe DB ping and Alembic revision check in the background worker. Does
          not run arbitrary commands, Git ingestion, retrieval, or model training.
        </p>

        {actionError ? <ErrorAlert message={actionError.message} code={actionError.code} /> : null}

        <form className="diagnostic-form" onSubmit={handleSubmit}>
          <div className="form-field">
            <label htmlFor="diag-note">Optional note (max 120 chars)</label>
            <input
              id="diag-note"
              type="text"
              className="input"
              maxLength={120}
              placeholder="e.g. Phase 01 smoke check"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              disabled={enqueueMutation.isPending}
            />
          </div>

          <div className="form-field" style={{ flex: "0 0 150px" }}>
            <label htmlFor="diag-steps">Probe steps</label>
            <select
              id="diag-steps"
              className="select"
              value={steps}
              onChange={(e) => setSteps(Number(e.target.value))}
              disabled={enqueueMutation.isPending}
            >
              <option value={1}>1 step</option>
              <option value={2}>2 steps</option>
              <option value={3}>3 steps</option>
            </select>
          </div>

          <button
            type="submit"
            className="btn btn-primary"
            disabled={enqueueMutation.isPending}
          >
            <Play size={15} aria-hidden="true" />
            <span>{enqueueMutation.isPending ? "Enqueuing…" : "Run diagnostic job"}</span>
          </button>
        </form>
      </div>

      {jobsQuery.isError ? (
        <ErrorAlert message="Failed to load job history from /api/v1/jobs." />
      ) : null}

      <div style={{ display: "flex", gap: 10, alignItems: "center", marginBottom: 12 }}>
        <label htmlFor="jobs-status-filter" className="subtle" style={{ fontSize: 12 }}>
          Status filter:
        </label>
        <select
          id="jobs-status-filter"
          className="select"
          style={{ width: 160 }}
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
        >
          <option value="">All statuses</option>
          <option value="queued">queued</option>
          <option value="running">running</option>
          <option value="succeeded">succeeded</option>
          <option value="failed">failed</option>
          <option value="cancelled">cancelled</option>
        </select>
      </div>

      <div className="table-wrap">
        {jobsQuery.isLoading ? (
          <div className="empty-state">Loading persisted job history…</div>
        ) : !jobsQuery.data || jobsQuery.data.items.length === 0 ? (
          <div className="empty-state">
            <div style={{ fontWeight: 600, marginBottom: 4 }}>No jobs recorded yet</div>
            <div className="subtle">Submit a platform diagnostic job above to test the worker.</div>
          </div>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Job ID / Type</th>
                <th>Status & Progress</th>
                <th>Attempts</th>
                <th>Timestamps</th>
                <th>Result / Error</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {jobsQuery.data.items.map((job) => (
                <tr key={job.id}>
                  <td>
                    <div className="mono" style={{ fontWeight: 600 }}>
                      {job.id.slice(0, 8)}…
                    </div>
                    <div className="subtle mono">{job.job_type}</div>
                  </td>
                  <td style={{ minWidth: 165 }}>
                    <StatusBadge variant={statusVariant(job.status)}>{job.status}</StatusBadge>
                    <div
                      className="progress-track"
                      role="progressbar"
                      aria-valuenow={job.progress_pct}
                      aria-valuemin={0}
                      aria-valuemax={100}
                      aria-label={`Progress ${job.progress_pct}%`}
                    >
                      <div
                        className="progress-fill"
                        style={{ width: `${job.progress_pct}%` }}
                      />
                    </div>
                    <div className="subtle" style={{ marginTop: 4 }}>
                      {job.progress_message ?? "—"} ({job.progress_pct}%)
                    </div>
                  </td>
                  <td className="mono">
                    {job.attempt}/{job.max_attempts}
                  </td>
                  <td className="subtle">
                    <div>Created: {new Date(job.created_at).toLocaleTimeString()}</div>
                    {job.finished_at ? (
                      <div>Done: {new Date(job.finished_at).toLocaleTimeString()}</div>
                    ) : null}
                  </td>
                  <td style={{ maxWidth: 320 }}>
                    {job.result ? (
                      <pre className="result-pre">{JSON.stringify(job.result, null, 2)}</pre>
                    ) : job.error_message_sanitized ? (
                      <span style={{ color: "#fecaca" }}>
                        <span className="mono">[{job.error_code}]</span>{" "}
                        {job.error_message_sanitized}
                      </span>
                    ) : (
                      <span className="subtle">—</span>
                    )}
                  </td>
                  <td>
                    {isActiveJob(job) ? (
                      <button
                        type="button"
                        className="btn btn-danger"
                        disabled={cancelMutation.isPending || job.cancel_requested}
                        onClick={() => cancelMutation.mutate(job.id)}
                      >
                        <Square size={13} aria-hidden="true" />
                        <span>{job.cancel_requested ? "Cancelling" : "Cancel"}</span>
                      </button>
                    ) : (job.status === "failed" || job.status === "cancelled") &&
                      ["platform_diagnostic", "ingest", "sync", "evaluation"].includes(
                        job.job_type,
                      ) ? (
                      <button
                        type="button"
                        className="btn btn-secondary"
                        disabled={retryMutation.isPending}
                        onClick={() => retryMutation.mutate(job.id)}
                      >
                        <RotateCcw size={13} aria-hidden="true" />
                        <span>Retry</span>
                      </button>
                    ) : (
                      <span className="subtle">Terminal</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
