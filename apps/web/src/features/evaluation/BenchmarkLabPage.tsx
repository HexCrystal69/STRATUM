import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BarChart3, Download, Play, RefreshCw } from "lucide-react";
import {
  ApiError,
  enqueueEvaluation,
  fetchEvaluationDetail,
  fetchEvaluations,
  fetchJobs,
  fetchModels,
  fetchRepositories,
  fetchSnapshots,
  getEvaluationExportUrl,
  type RetrievalQueryRequest,
} from "../../api/client";
import { ErrorAlert } from "../../components/ErrorAlert";
import { StatusBadge } from "../../components/StatusBadge";

function classifyDatasetLabel(protocolId: string, config: Record<string, unknown> | undefined): string {
  if (config?.dataset_label === "fixture_smoke" || protocolId === "fixture_smoke_v1") {
    return "fixture_smoke";
  }
  if (protocolId.includes("v3")) return "diagnostic_v3";
  return "prior_baseline";
}

export function BenchmarkLabPage() {
  const queryClient = useQueryClient();

  const [modeFilter, setModeFilter] = useState("");
  const [protoFilter, setProtoFilter] = useState("");
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);

  const [evalRepoId, setEvalRepoId] = useState("");
  const [evalCommitSha, setEvalCommitSha] = useState("");
  const [evalMode, setEvalMode] = useState<RetrievalQueryRequest["mode"]>("bm25");
  const [evalCkptKey, setEvalCkptKey] = useState("");
  const [evalSeed, setEvalSeed] = useState(42);
  const [activeEvalJobId, setActiveEvalJobId] = useState<string | null>(null);
  const [evalError, setEvalError] = useState<{ code?: string; message: string } | null>(null);
  const [evalNotice, setEvalNotice] = useState<string | null>(null);

  const reposQuery = useQuery({
    queryKey: ["repositories", 50, 0],
    queryFn: () => fetchRepositories(50, 0),
  });

  const snapshotsQuery = useQuery({
    queryKey: ["snapshots", evalRepoId],
    queryFn: () => fetchSnapshots(evalRepoId, 50, 0),
    enabled: Boolean(evalRepoId),
  });

  const modelsQuery = useQuery({
    queryKey: ["models-overview", evalRepoId],
    queryFn: () => fetchModels(evalRepoId || undefined),
  });

  const evalsQuery = useQuery({
    queryKey: ["evaluations-lab", modeFilter, protoFilter],
    queryFn: () =>
      fetchEvaluations(100, 0, {
        mode: modeFilter || undefined,
        protocolId: protoFilter || undefined,
      }),
  });

  const detailQuery = useQuery({
    queryKey: ["evaluation-detail", selectedRunId],
    queryFn: () => fetchEvaluationDetail(selectedRunId!),
    enabled: Boolean(selectedRunId),
  });

  const jobsQuery = useQuery({
    queryKey: ["jobs", 25, 0],
    queryFn: () => fetchJobs(25, 0),
    refetchInterval: activeEvalJobId ? 1500 : false,
    enabled: Boolean(activeEvalJobId),
  });

  useEffect(() => {
    const firstReady = reposQuery.data?.items.find((r) => Boolean(r.resolved_commit_sha));
    if (!evalRepoId && firstReady) setEvalRepoId(firstReady.id);
  }, [reposQuery.data, evalRepoId]);

  useEffect(() => {
    const snaps = snapshotsQuery.data?.items ?? [];
    if (snaps.length > 0 && !snaps.some((s) => s.commit_sha === evalCommitSha)) {
      const cur = snaps.find((s) => s.is_current) ?? snaps[0];
      if (cur) setEvalCommitSha(cur.commit_sha);
    }
  }, [snapshotsQuery.data, evalCommitSha]);

  useEffect(() => {
    if (!activeEvalJobId) return;
    const job = jobsQuery.data?.items.find((j) => j.id === activeEvalJobId);
    if (!job) return;
    if (["succeeded", "failed", "cancelled"].includes(job.status)) {
      setActiveEvalJobId(null);
      if (job.status === "succeeded") {
        setEvalError(null);
        const runId = (job.result as Record<string, unknown> | null)?.evaluation_run_id;
        setEvalNotice(`Evaluation job ${job.id} succeeded (run=${String(runId ?? "saved")}).`);
        if (typeof runId === "string") setSelectedRunId(runId);
      } else {
        setEvalNotice(null);
        setEvalError({
          code: job.error_code ?? job.status.toUpperCase(),
          message: job.error_message_sanitized ?? `Evaluation job ended with '${job.status}'.`,
        });
      }
      void queryClient.invalidateQueries({ queryKey: ["evaluations-lab"] });
      void queryClient.invalidateQueries({ queryKey: ["evaluations-count"] });
    }
  }, [activeEvalJobId, jobsQuery.data, queryClient]);

  const enqueueMut = useMutation({
    mutationFn: () =>
      enqueueEvaluation({
        repository_id: evalRepoId,
        commit_sha: evalCommitSha,
        protocol_id: "fixture_smoke_v1",
        mode: evalMode,
        checkpoint_key: evalCkptKey || null,
        seed: evalSeed,
        top_k: 10,
        allow_degraded: false,
      }),
    onSuccess: (res) => {
      setEvalError(null);
      setActiveEvalJobId(res.job_id);
      setEvalNotice(`Enqueued fixture_smoke_v1 evaluation job ${res.job_id} (${res.mode}).`);
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    },
    onError: (err) => {
      setEvalNotice(null);
      setEvalError(
        err instanceof ApiError
          ? { code: err.code, message: err.message }
          : { message: "Failed to enqueue evaluation job." },
      );
    },
  });

  const runs = evalsQuery.data?.items ?? [];
  const chartMetrics = (detailQuery.data?.metrics ?? []).filter(
    (m) =>
      m.slice_key === "overall" &&
      ["recall_at_1", "recall_at_5", "mrr_at_10", "ndcg_at_10", "no_answer_recall"].includes(
        m.metric_name,
      ) &&
      typeof m.metric_value === "number",
  );

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Benchmark Lab</h1>
          <p className="muted" style={{ margin: "4px 0 0" }}>
            Run allowlisted <span className="mono">fixture_smoke_v1</span> evaluation jobs, inspect
            persisted historical runs (including all 120 baseline/B6 records), and export verified
            artifacts.
          </p>
        </div>
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => void evalsQuery.refetch()}
          disabled={evalsQuery.isFetching}
        >
          <RefreshCw size={15} aria-hidden="true" />
          <span>Refresh</span>
        </button>
      </div>

      {/* Run Fixture Smoke Evaluation Form */}
      <div className="card" style={{ marginBottom: 18 }}>
        <div className="card-title">
          <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
            <Play size={16} aria-hidden="true" />
            <span>Run Allowlisted Evaluation Job (fixture_smoke_v1)</span>
          </span>
          <StatusBadge variant="neutral">Fixture smoke only</StatusBadge>
        </div>
        {evalError ? <ErrorAlert message={evalError.message} code={evalError.code} /> : null}
        {evalNotice ? (
          <div className="alert alert-info" role="status">
            {evalNotice}
          </div>
        ) : null}
        <form
          className="diagnostic-form"
          onSubmit={(e) => {
            e.preventDefault();
            if (!evalRepoId || !evalCommitSha) {
              setEvalError({ message: "Select a repository and ready snapshot commit." });
              return;
            }
            enqueueMut.mutate();
          }}
          noValidate
        >
          <div className="form-field" style={{ flex: "1 1 180px" }}>
            <label htmlFor="eval-repo">Repository</label>
            <select
              id="eval-repo"
              className="select"
              value={evalRepoId}
              onChange={(e) => {
                setEvalRepoId(e.target.value);
                setEvalCommitSha("");
              }}
            >
              <option value="">Select repository…</option>
              {(reposQuery.data?.items ?? [])
                .filter((r) => Boolean(r.resolved_commit_sha))
                .map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.name}
                  </option>
                ))}
            </select>
          </div>

          <div className="form-field" style={{ flex: "1 1 190px" }}>
            <label htmlFor="eval-commit">Snapshot SHA</label>
            <select
              id="eval-commit"
              className="select mono"
              value={evalCommitSha}
              onChange={(e) => setEvalCommitSha(e.target.value)}
            >
              {(snapshotsQuery.data?.items ?? []).map((s) => (
                <option key={s.id} value={s.commit_sha}>
                  {s.commit_sha.slice(0, 12)} (gen #{s.generation_seq ?? "—"})
                </option>
              ))}
            </select>
          </div>

          <div className="form-field" style={{ flex: "0 0 155px" }}>
            <label htmlFor="eval-mode">Mode</label>
            <select
              id="eval-mode"
              className="select mono"
              value={evalMode}
              onChange={(e) => setEvalMode(e.target.value as RetrievalQueryRequest["mode"])}
            >
              <option value="bm25">bm25 (B1)</option>
              <option value="dynamic_memory">dynamic_memory</option>
              <option value="trained_stair">trained_stair (B6)</option>
              <option value="stratum">stratum (P1)</option>
            </select>
          </div>

          <div className="form-field" style={{ flex: "1 1 190px" }}>
            <label htmlFor="eval-ckpt">Checkpoint (optional)</label>
            <select
              id="eval-ckpt"
              className="select mono"
              value={evalCkptKey}
              onChange={(e) => setEvalCkptKey(e.target.value)}
            >
              <option value="">Active tuple / default</option>
              {(modelsQuery.data?.checkpoints ?? []).map((c) => (
                <option key={c.id} value={c.checkpoint_key}>
                  {c.checkpoint_key}
                </option>
              ))}
            </select>
          </div>

          <div className="form-field" style={{ flex: "0 0 85px" }}>
            <label htmlFor="eval-seed">Seed</label>
            <input
              id="eval-seed"
              type="number"
              className="input mono"
              value={evalSeed}
              min={0}
              max={100000}
              onChange={(e) => setEvalSeed(Number(e.target.value) || 42)}
            />
          </div>

          <button
            type="submit"
            className="btn btn-primary"
            disabled={enqueueMut.isPending || Boolean(activeEvalJobId)}
          >
            <Play size={15} aria-hidden="true" />
            <span>{activeEvalJobId ? "Running…" : "Run eval"}</span>
          </button>
        </form>
      </div>

      {/* Filters & Run History Table */}
      <div className="card" style={{ marginBottom: 18 }}>
        <div className="card-title">
          <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
            <BarChart3 size={16} aria-hidden="true" />
            <span>Persisted Evaluation Runs</span>
          </span>
          <StatusBadge variant="neutral">{evalsQuery.data?.total ?? 0} total</StatusBadge>
        </div>
        <div className="diagnostic-form" style={{ marginBottom: 12 }}>
          <div className="form-field" style={{ flex: "0 0 180px" }}>
            <label htmlFor="filter-eval-mode">Filter by mode</label>
            <select
              id="filter-eval-mode"
              className="select mono"
              value={modeFilter}
              onChange={(e) => setModeFilter(e.target.value)}
            >
              <option value="">All modes</option>
              <option value="bm25">bm25</option>
              <option value="dense">dense</option>
              <option value="hybrid">hybrid</option>
              <option value="dsi">dsi</option>
              <option value="zero_shot_structural">zero_shot_structural</option>
              <option value="trained_stair">trained_stair</option>
              <option value="stratum">stratum</option>
            </select>
          </div>
          <div className="form-field" style={{ flex: "0 0 220px" }}>
            <label htmlFor="filter-eval-proto">Filter by protocol</label>
            <input
              id="filter-eval-proto"
              type="text"
              className="input mono"
              placeholder="e.g. fixture_smoke_v1"
              value={protoFilter}
              onChange={(e) => setProtoFilter(e.target.value)}
            />
          </div>
        </div>

        <div className="table-wrap" style={{ maxHeight: 340, overflowY: "auto" }}>
          <table>
            <thead>
              <tr>
                <th>Protocol / Label</th>
                <th>Mode</th>
                <th>Split</th>
                <th>Seed</th>
                <th>Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {runs.length === 0 ? (
                <tr>
                  <td colSpan={6} className="subtle" style={{ textAlign: "center", padding: 18 }}>
                    No evaluation runs match the selected filters.
                  </td>
                </tr>
              ) : (
                runs.map((run) => (
                  <tr key={run.id}>
                    <td>
                      <div className="mono" style={{ fontSize: 12 }}>
                        {run.protocol_id}
                      </div>
                      <div className="subtle" style={{ fontSize: 11 }}>
                        {classifyDatasetLabel(run.protocol_id, undefined)} ·{" "}
                        {run.job_id ? `job=${run.job_id.slice(0, 8)}` : "imported historical"}
                      </div>
                    </td>
                    <td className="mono">{run.mode}</td>
                    <td className="mono" style={{ fontSize: 12 }}>
                      {run.split}
                    </td>
                    <td className="mono">{run.seed}</td>
                    <td>
                      <StatusBadge
                        variant={
                          run.status === "succeeded"
                            ? "ok"
                            : run.status === "blocked"
                              ? "warn"
                              : "err"
                        }
                      >
                        {run.status}
                      </StatusBadge>
                    </td>
                    <td>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        style={{ padding: "4px 10px", fontSize: 12 }}
                        onClick={() => setSelectedRunId(run.id)}
                      >
                        Inspect
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Selected Run Metrics Detail + Bar Chart + Safe Export */}
      {selectedRunId && detailQuery.data ? (
        <div className="card">
          <div className="card-title">
            <span>
              Run Detail — <span className="mono">{detailQuery.data.mode}</span> ·{" "}
              <span className="mono">{detailQuery.data.split}</span>
            </span>
            <div style={{ display: "flex", gap: 8 }}>
              <a
                href={getEvaluationExportUrl(detailQuery.data.id, "json")}
                className="btn btn-secondary"
                style={{ textDecoration: "none", fontSize: 12 }}
              >
                <Download size={14} aria-hidden="true" />
                <span>JSON</span>
              </a>
              <a
                href={getEvaluationExportUrl(detailQuery.data.id, "csv")}
                className="btn btn-secondary"
                style={{ textDecoration: "none", fontSize: 12 }}
              >
                <Download size={14} aria-hidden="true" />
                <span>CSV</span>
              </a>
            </div>
          </div>

          <div className="subtle mono" style={{ fontSize: 11, marginBottom: 10 }}>
            run_id={detailQuery.data.id} · proto_sha=
            {detailQuery.data.protocol_sha256.slice(0, 12)}… · artifact_sha=
            {(detailQuery.data.raw_artifact_sha256 ?? "").slice(0, 12)}…
          </div>
          {detailQuery.data.limitations_note ? (
            <div className="alert alert-info" style={{ fontSize: 12 }}>
              {detailQuery.data.limitations_note}
            </div>
          ) : null}

          {chartMetrics.length > 0 ? (
            <div style={{ marginBottom: 14 }}>
              <div className="subtle" style={{ fontSize: 12, marginBottom: 6 }}>
                Overall measured metrics (0.0 – 1.0 scale, real computed outputs):
              </div>
              <svg
                role="img"
                aria-label="Measured evaluation metrics bar chart"
                viewBox={`0 0 560 ${chartMetrics.length * 32 + 12}`}
                style={{ width: "100%", maxWidth: 560, height: "auto" }}
              >
                {chartMetrics.map((m, i) => {
                  const val = Math.max(0, Math.min(1, Number(m.metric_value ?? 0)));
                  const y = i * 32 + 6;
                  return (
                    <g key={m.metric_name}>
                      <text x={0} y={y + 15} fill="#cbd5e1" fontSize={12} fontFamily="monospace">
                        {m.metric_name}
                      </text>
                      <rect x={165} y={y + 3} width={310} height={16} rx={4} fill="#1e293b" />
                      <rect
                        x={165}
                        y={y + 3}
                        width={Math.round(val * 310)}
                        height={16}
                        rx={4}
                        fill="#38bdf8"
                      />
                      <text x={485} y={y + 15} fill="#e2e8f0" fontSize={12} fontFamily="monospace">
                        {val.toFixed(3)} (n={m.sample_count})
                      </text>
                    </g>
                  );
                })}
              </svg>
            </div>
          ) : null}

          <div className="table-wrap" style={{ maxHeight: 280, overflowY: "auto" }}>
            <table>
              <thead>
                <tr>
                  <th>Slice</th>
                  <th>Metric</th>
                  <th>Value</th>
                  <th>n</th>
                </tr>
              </thead>
              <tbody>
                {detailQuery.data.metrics.map((m) => (
                  <tr key={`${m.slice_key}-${m.metric_name}`}>
                    <td className="mono" style={{ fontSize: 12 }}>
                      {m.slice_key}
                    </td>
                    <td className="mono" style={{ fontSize: 12 }}>
                      {m.metric_name}
                    </td>
                    <td className="mono">
                      {m.metric_value === null || m.metric_value === undefined
                        ? "—"
                        : m.metric_value.toFixed(4)}
                    </td>
                    <td className="mono">{m.sample_count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </div>
  );
}
