import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { BarChart3, Search } from "lucide-react";
import {
  ApiError,
  executeRetrievalQuery,
  fetchDynamicMemoryStatus,
  fetchEvaluationDetail,
  fetchEvaluations,
  fetchModels,
  fetchRepositories,
  fetchRetrievalModes,
  fetchSnapshots,
  fetchSymbolEvidence,
  type RetrievalModeStatus,
  type RetrievalQueryRequest,
  type RetrievalQueryResponse,
} from "../../api/client";
import { ErrorAlert } from "../../components/ErrorAlert";
import { StatusBadge } from "../../components/StatusBadge";

function modeBadgeVariant(mode: RetrievalModeStatus): "ok" | "warn" | "neutral" {
  if (mode.available) return "ok";
  if (mode.status === "offline_ml_runtime") return "warn";
  return "neutral";
}

export function SearchPage() {
  const [selectedRepoId, setSelectedRepoId] = useState("");
  const [selectedCommitSha, setSelectedCommitSha] = useState("");
  const [mode, setMode] = useState<RetrievalQueryRequest["mode"]>("bm25");
  const [checkpointKey, setCheckpointKey] = useState("");
  const [queryText, setQueryText] = useState("");
  const [topK, setTopK] = useState(10);

  const [lastResponse, setLastResponse] = useState<RetrievalQueryResponse | null>(null);
  const [queryError, setQueryError] = useState<{ code?: string; message: string } | null>(null);
  const [selectedSymbolId, setSelectedSymbolId] = useState<string | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const activeAbortRef = useRef<AbortController | null>(null);
  const requestSeqRef = useRef(0);

  const modelsQuery = useQuery({
    queryKey: ["models-overview", selectedRepoId],
    queryFn: () => fetchModels(selectedRepoId || undefined),
  });

  const reposQuery = useQuery({
    queryKey: ["repositories", 50, 0],
    queryFn: () => fetchRepositories(50, 0),
  });

  const modesQuery = useQuery({
    queryKey: ["retrieval-modes"],
    queryFn: () => fetchRetrievalModes(),
  });

  const snapshotsQuery = useQuery({
    queryKey: ["snapshots", selectedRepoId],
    queryFn: () => fetchSnapshots(selectedRepoId, 50, 0),
    enabled: Boolean(selectedRepoId),
  });

  const evaluationsQuery = useQuery({
    queryKey: ["evaluations", 50, 0],
    queryFn: () => fetchEvaluations(50, 0),
  });

  const dynamicStatusQuery = useQuery({
    queryKey: ["dynamic-memory", selectedRepoId, selectedCommitSha],
    queryFn: () => fetchDynamicMemoryStatus(selectedRepoId, selectedCommitSha),
    enabled: Boolean(selectedRepoId && selectedCommitSha),
  });

  const evalDetailQuery = useQuery({
    queryKey: ["evaluation-detail", selectedRunId],
    queryFn: () => fetchEvaluationDetail(selectedRunId!),
    enabled: Boolean(selectedRunId),
  });

  const evidenceQuery = useQuery({
    queryKey: [
      "retrieval-evidence",
      lastResponse?.repository_id,
      lastResponse?.resolved_commit_sha,
      selectedSymbolId,
    ],
    queryFn: () =>
      fetchSymbolEvidence(
        lastResponse!.repository_id,
        lastResponse!.resolved_commit_sha,
        selectedSymbolId!,
      ),
    enabled: Boolean(
      lastResponse?.repository_id && lastResponse?.resolved_commit_sha && selectedSymbolId,
    ),
  });

  // Auto-select first ready repo & its current snapshot
  useEffect(() => {
    const firstReady = reposQuery.data?.items.find((r) => Boolean(r.resolved_commit_sha));
    if (!selectedRepoId && firstReady) {
      setSelectedRepoId(firstReady.id);
    }
  }, [reposQuery.data, selectedRepoId]);

  useEffect(() => {
    const snaps = snapshotsQuery.data?.items ?? [];
    if (snaps.length === 0) return;
    if (!snaps.some((s) => s.commit_sha === selectedCommitSha)) {
      const cur = snaps.find((s) => s.is_current) ?? snaps[0];
      if (cur) setSelectedCommitSha(cur.commit_sha);
    }
  }, [snapshotsQuery.data, selectedCommitSha]);

  const queryMutation = useMutation({
    mutationFn: async () => {
      activeAbortRef.current?.abort();
      const ac = new AbortController();
      activeAbortRef.current = ac;
      const mySeq = ++requestSeqRef.current;
      const res = await executeRetrievalQuery(
        {
          repository_id: selectedRepoId,
          commit_sha: selectedCommitSha,
          query: queryText.trim(),
          mode,
          top_k: topK,
          allow_degraded: false,
          checkpoint_key: checkpointKey || null,
        },
        ac.signal,
      );
      return { res, mySeq };
    },
    onSuccess: ({ res, mySeq }) => {
      if (mySeq !== requestSeqRef.current) return; // ignore stale response
      setQueryError(null);
      setLastResponse(res);
      setSelectedSymbolId(null);
    },
    onError: (err) => {
      if (err instanceof DOMException && err.name === "AbortError") return;
      setLastResponse(null);
      setSelectedSymbolId(null);
      if (err instanceof ApiError) {
        setQueryError({ code: err.code, message: err.message });
      } else {
        setQueryError({ message: "Retrieval request failed." });
      }
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedRepoId || !selectedCommitSha || !queryText.trim()) {
      setQueryError({
        message: "Select an authorized repository, exact snapshot commit, and enter a query.",
      });
      return;
    }
    queryMutation.mutate();
  };

  const modes = modesQuery.data?.modes ?? [];
  const evalRuns = evaluationsQuery.data?.items ?? [];

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Retrieval Workspace</h1>
          <p className="muted" style={{ margin: "4px 0 0" }}>
            Execute version-pinned baseline retrieval against immutable ready snapshots. No silent
            fallback between modes; every returned symbol passes snapshot, scope, and SHA-256
            validation.
          </p>
        </div>
        <StatusBadge variant="neutral">Phase 08 · Full Workbench</StatusBadge>
      </div>

      {/* Mode Readiness Matrix */}
      <div className="card" style={{ marginBottom: 18 }}>
        <div className="card-title">
          <span>Retrieval Mode Readiness (Honest Runtime State)</span>
        </div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
            {modes.map((m) => (
              <div
                key={m.mode}
                style={{
                  border: "1px solid rgba(148,163,184,0.22)",
                  borderRadius: 8,
                  padding: "8px 10px",
                  minWidth: 165,
                }}
                title={m.detail}
              >
                <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                  <span className="mono" style={{ fontSize: 12, fontWeight: 600 }}>
                    {m.baseline_id} · {m.mode}
                  </span>
                  <StatusBadge variant={modeBadgeVariant(m)}>{m.status}</StatusBadge>
                </div>
              </div>
            ))}
          </div>
          {dynamicStatusQuery.data ? (
            <div className="subtle mono" style={{ fontSize: 11, marginTop: 10 }}>
              dynamic_memory={dynamicStatusQuery.data.status}
              {dynamicStatusQuery.data.status === "ready"
                ? ` · rev=#${dynamicStatusQuery.data.revision_seq ?? "—"}` +
                  ` · anchor=${dynamicStatusQuery.data.anchor_kind ?? "—"}` +
                  `(${(dynamicStatusQuery.data.anchor_commit_sha ?? "").slice(0, 8)})` +
                  ` · members=${dynamicStatusQuery.data.member_count}` +
                  ` · tombstones=${dynamicStatusQuery.data.tombstone_count}` +
                  ` · reused=${dynamicStatusQuery.data.reused_entry_count}` +
                  ` · checksum=${(dynamicStatusQuery.data.logical_checksum_sha256 ?? "").slice(0, 10)}…`
                : ""}
            </div>
          ) : null}
      </div>

      {/* Query Form */}
      <div className="card" style={{ marginBottom: 18 }}>
        <div className="card-title">
          <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
            <Search size={16} aria-hidden="true" />
            <span>Version-Pinned Retrieval Query</span>
          </span>
        </div>
        {queryError ? <ErrorAlert message={queryError.message} code={queryError.code} /> : null}
        <form onSubmit={handleSubmit} className="diagnostic-form" noValidate>
          <div className="form-field" style={{ flex: "1 1 190px" }}>
            <label htmlFor="ret-repo">Repository</label>
            <select
              id="ret-repo"
              className="select"
              value={selectedRepoId}
              onChange={(e) => {
                setSelectedRepoId(e.target.value);
                setSelectedCommitSha("");
                setLastResponse(null);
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

          <div className="form-field" style={{ flex: "1 1 200px" }}>
            <label htmlFor="ret-snapshot">Pinned Snapshot</label>
            <select
              id="ret-snapshot"
              className="select mono"
              value={selectedCommitSha}
              onChange={(e) => {
                setSelectedCommitSha(e.target.value);
                setLastResponse(null);
              }}
              disabled={!selectedRepoId}
            >
              {(snapshotsQuery.data?.items ?? []).map((s) => (
                <option key={s.id} value={s.commit_sha}>
                  {s.commit_sha.slice(0, 12)} (gen #{s.generation_seq ?? "—"})
                  {s.is_current ? " · current" : ""}
                </option>
              ))}
            </select>
          </div>

          <div className="form-field" style={{ flex: "0 0 185px" }}>
            <label htmlFor="ret-mode">Mode</label>
            <select
              id="ret-mode"
              className="select mono"
              value={mode}
              onChange={(e) => setMode(e.target.value as RetrievalQueryRequest["mode"])}
            >
              {modes.length > 0 ? (
                modes.map((m) => (
                  <option key={m.mode} value={m.mode}>
                    {m.baseline_id} · {m.mode} ({m.status === "ready" ? "live" : m.status})
                  </option>
                ))
              ) : (
                <>
                  <option value="bm25">B1 · bm25</option>
                  <option value="dense">B2 · dense</option>
                  <option value="hybrid">B3 · hybrid</option>
                  <option value="dsi">B4 · dsi</option>
                  <option value="zero_shot_structural">B5 · zero_shot_structural</option>
                  <option value="trained_stair">B6 · trained_stair</option>
                  <option value="dynamic_memory">DYN · dynamic_memory</option>
                  <option value="stair_dynamic_prototype">B6+DYN · stair_dynamic_prototype</option>
                  <option value="stratum">P1 · stratum</option>
                </>
              )}
            </select>
          </div>

          <div className="form-field" style={{ flex: "0 0 185px" }}>
            <label htmlFor="ret-ckpt">Checkpoint (optional)</label>
            <select
              id="ret-ckpt"
              className="select mono"
              value={checkpointKey}
              onChange={(e) => setCheckpointKey(e.target.value)}
            >
              <option value="">
                Active tuple
                {modelsQuery.data?.active_tuple
                  ? ` (${modelsQuery.data.active_tuple.checkpoint_key})`
                  : " / default"}
              </option>
              {(modelsQuery.data?.checkpoints ?? []).map((ck) => (
                <option key={ck.id} value={ck.checkpoint_key}>
                  {ck.checkpoint_key}
                </option>
              ))}
            </select>
          </div>

          <div className="form-field" style={{ flex: "0 0 85px" }}>
            <label htmlFor="ret-topk">Top-k</label>
            <input
              id="ret-topk"
              type="number"
              min={1}
              max={50}
              className="input mono"
              value={topK}
              onChange={(e) => setTopK(Math.max(1, Math.min(50, Number(e.target.value) || 10)))}
            />
          </div>

          <div className="form-field" style={{ flex: "2 1 300px" }}>
            <label htmlFor="ret-query">Natural-Language Query</label>
            <input
              id="ret-query"
              type="text"
              className="input"
              maxLength={2048}
              placeholder="e.g. register a plugin and compute hook execution order"
              value={queryText}
              onChange={(e) => setQueryText(e.target.value)}
              required
            />
          </div>

          <button type="submit" className="btn btn-primary" disabled={queryMutation.isPending}>
            <Search size={15} aria-hidden="true" />
            <span>{queryMutation.isPending ? "Searching…" : "Run query"}</span>
          </button>
        </form>
      </div>

      {/* Results + Verified Evidence */}
      {lastResponse ? (
        <div className="card" style={{ marginBottom: 18 }}>
          <div className="card-title">
            <span>
              Results — <span className="mono">{lastResponse.mode}</span> ·{" "}
              <span className="mono">{lastResponse.resolved_commit_sha.slice(0, 12)}</span> · gen #
              {lastResponse.generation_seq ?? "—"}
            </span>
            <span className="subtle mono" style={{ fontSize: 12 }}>
              {lastResponse.model_id
                ? `${lastResponse.model_id}@${(lastResponse.model_revision ?? "").slice(0, 10)} · `
                : ""}
              {lastResponse.latency_ms} ms · raw_invalid={lastResponse.raw_invalid_count} · rejected=
              {lastResponse.rejected_count} · abstained={String(lastResponse.abstained)}
            </span>
          </div>

          {lastResponse.trace &&
          typeof lastResponse.trace === "object" &&
          ("checkpoint_key" in lastResponse.trace || "adapter_sha256" in lastResponse.trace) ? (
            <div className="subtle mono" style={{ fontSize: 11, marginBottom: 10 }}>
              checkpoint=
              {String((lastResponse.trace as Record<string, unknown>).checkpoint_key ?? "—")} ·
              adapter_sha=
              {String((lastResponse.trace as Record<string, unknown>).adapter_sha256 ?? "").slice(
                0,
                12,
              )}
              … · active_epoch=
              {String((lastResponse.trace as Record<string, unknown>).active_tuple_epoch ?? "—")}
            </div>
          ) : null}

          {lastResponse.trace &&
          typeof lastResponse.trace === "object" &&
          "route_action" in lastResponse.trace ? (
            <div className="subtle mono" style={{ fontSize: 11, marginBottom: 10 }}>
              p1_action=
              {String((lastResponse.trace as Record<string, unknown>).route_action ?? "")} ·
              reason=
              {String((lastResponse.trace as Record<string, unknown>).route_reason ?? "—")} ·
              degraded=
              {String((lastResponse.trace as Record<string, unknown>).degraded ?? false)} ·
              policy=
              {String((lastResponse.trace as Record<string, unknown>).router_policy_version ?? "")}
            </div>
          ) : null}

          {lastResponse.trace &&
          typeof lastResponse.trace === "object" &&
          "fusion" in lastResponse.trace ? (
            <div className="subtle mono" style={{ fontSize: 11, marginBottom: 10 }}>
              fusion={String((lastResponse.trace as Record<string, unknown>).fusion ?? "")} · k0=
              {String((lastResponse.trace as Record<string, unknown>).rrf_k0 ?? "—")} ·
              parametric_hits=
              {String((lastResponse.trace as Record<string, unknown>).parametric_hits ?? 0)} ·
              dynamic_hits=
              {String((lastResponse.trace as Record<string, unknown>).dynamic_hits ?? 0)} ·
              parametric_ms=
              {String((lastResponse.trace as Record<string, unknown>).parametric_latency_ms ?? "—")} ·
              dynamic_ms=
              {String((lastResponse.trace as Record<string, unknown>).dynamic_latency_ms ?? "—")}
            </div>
          ) : null}

          {lastResponse.trace &&
          typeof lastResponse.trace === "object" &&
          "algorithm_version" in lastResponse.trace ? (
            <div className="subtle mono" style={{ fontSize: 11, marginBottom: 10 }}>
              algo=
              {String((lastResponse.trace as Record<string, unknown>).algorithm_version ?? "")} ·
              anchor=
              {String((lastResponse.trace as Record<string, unknown>).anchor_kind ?? "—")} ·
              members=
              {String((lastResponse.trace as Record<string, unknown>).member_count ?? 0)} ·
              tombstones=
              {String((lastResponse.trace as Record<string, unknown>).tombstone_count ?? 0)} ·
              inspected=
              {String((lastResponse.trace as Record<string, unknown>).inspected_candidates ?? 0)}
            </div>
          ) : null}

          {lastResponse.trace &&
          typeof lastResponse.trace === "object" &&
          "trie_sha256" in lastResponse.trace ? (
            <div className="subtle mono" style={{ fontSize: 11, marginBottom: 10 }}>
              constrained_trie=
              {String((lastResponse.trace as Record<string, unknown>).trie_sha256 ?? "").slice(
                0,
                12,
              )}
              … · beam=
              {String((lastResponse.trace as Record<string, unknown>).beam_width ?? "—")} ·
              raw_unconstrained=
              {String(
                (lastResponse.trace as Record<string, unknown>).raw_unconstrained_addr ?? "none",
              )}
            </div>
          ) : null}

          {lastResponse.abstained ? (
            <div className="alert alert-info" role="status">
              Abstained ({lastResponse.abstention_reason ?? "NO_VALID_CANDIDATES"}) — zero valid
              matching candidates in this snapshot.
            </div>
          ) : (
            <div className="table-wrap" style={{ marginBottom: 14 }}>
              <table>
                <thead>
                  <tr>
                    <th>Rank</th>
                    <th>Qualified Address</th>
                    <th>Kind</th>
                    <th>Lines</th>
                    <th>Score ({lastResponse.results[0]?.score_type ?? "raw"})</th>
                    <th>Validation</th>
                    <th>Evidence</th>
                  </tr>
                </thead>
                <tbody>
                  {lastResponse.results.map((r) => (
                    <tr key={r.symbol_version_id}>
                      <td className="mono">#{r.rank}</td>
                      <td className="mono" style={{ fontSize: 12 }}>
                        <div>{r.qualified_address}</div>
                        <div className="subtle" style={{ fontSize: 11 }}>
                          sv={r.symbol_version_id.slice(0, 14)}… · ln={r.lineage_id.slice(0, 14)}…
                        </div>
                      </td>
                      <td>{r.symbol_kind}</td>
                      <td className="mono">
                        {r.start_line}–{r.end_line}
                      </td>
                      <td className="mono">{r.score.toFixed(4)}</td>
                      <td>
                        <StatusBadge variant="ok">{r.validation_status}</StatusBadge>
                      </td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          onClick={() => setSelectedSymbolId(r.symbol_version_id)}
                        >
                          View
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {selectedSymbolId ? (
            evidenceQuery.isLoading ? (
              <div className="muted">Verifying SHA-256 source evidence…</div>
            ) : evidenceQuery.isError ? (
              <ErrorAlert message="Failed to verify source evidence." />
            ) : evidenceQuery.data ? (
              <div>
                <div className="subtle mono" style={{ fontSize: 11, marginBottom: 6 }}>
                  {evidenceQuery.data.file_path}:{evidenceQuery.data.start_line}-
                  {evidenceQuery.data.end_line} · commit=
                  {evidenceQuery.data.commit_sha.slice(0, 12)} · body_sha256=
                  {evidenceQuery.data.body_hash.slice(0, 16)}… · hash_verified=
                  <strong>{String(evidenceQuery.data.hash_verified)}</strong>
                </div>
                <pre className="result-pre" style={{ maxHeight: 300, overflow: "auto" }}>
                  <code>{evidenceQuery.data.source_text}</code>
                </pre>
              </div>
            ) : null
          ) : null}
        </div>
      ) : null}

      {/* Persisted Real Evaluation Runs */}
      <div className="card">
        <div className="card-title">
          <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
            <BarChart3 size={16} aria-hidden="true" />
            <span>Persisted Baseline Evaluation Runs</span>
          </span>
          <StatusBadge variant="neutral">{evalRuns.length} run(s)</StatusBadge>
        </div>
        {evaluationsQuery.isLoading ? (
          <div className="muted">Loading persisted evaluation runs…</div>
        ) : evalRuns.length === 0 ? (
          <div className="subtle">
            No persisted evaluation runs loaded into PostgreSQL yet. Run the Phase 04 baseline
            evaluation runner to populate real measured metrics.
          </div>
        ) : (
          <div className="table-wrap" style={{ marginBottom: 14 }}>
            <table>
              <thead>
                <tr>
                  <th>Mode</th>
                  <th>Split</th>
                  <th>Model</th>
                  <th>Seed</th>
                  <th>Status</th>
                  <th>Metrics</th>
                </tr>
              </thead>
              <tbody>
                {evalRuns.map((run) => (
                  <tr key={run.id}>
                    <td className="mono">{run.mode}</td>
                    <td className="mono">{run.split}</td>
                    <td className="mono" style={{ fontSize: 12 }}>
                      {run.model_id ?? "non-neural"}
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
                        onClick={() => setSelectedRunId(run.id)}
                      >
                        Inspect
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {selectedRunId && evalDetailQuery.data ? (
          <div>
            <div className="subtle mono" style={{ fontSize: 11, marginBottom: 6 }}>
              protocol={evalDetailQuery.data.protocol_id} · sha=
              {evalDetailQuery.data.protocol_sha256.slice(0, 12)}… · dataset_sha=
              {evalDetailQuery.data.dataset_manifest_sha256.slice(0, 12)}…
            </div>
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
                  {evalDetailQuery.data.metrics.map((m) => (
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
    </div>
  );
}
