import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  ChevronDown,
  ChevronRight,
  GitBranch,
  GitCompare,
  GitCommitHorizontal,
  RefreshCw,
} from "lucide-react";
import {
  ApiError,
  fetchJobs,
  fetchRepositoryDetail,
  fetchSnapshotDiff,
  fetchSnapshots,
  fetchSnapshotStructure,
  fetchSymbolEvidence,
  syncRepository,
  type SnapshotSummary,
  type SymbolStructureItem,
} from "../../api/client";
import { ErrorAlert } from "../../components/ErrorAlert";
import { StatusBadge } from "../../components/StatusBadge";

function changeVariant(kind: string): "ok" | "warn" | "err" | "neutral" {
  switch (kind) {
    case "added":
    case "moved":
    case "renamed":
    case "moved_and_renamed":
    case "renamed_or_moved_fuzzy":
      return "ok";
    case "modified":
      return "warn";
    case "deleted":
      return "err";
    case "ambiguous_match":
    case "indeterminate":
      return "warn";
    default:
      return "neutral";
  }
}

interface TreeNodeProps {
  repoId: string;
  commitSha: string;
  node: SymbolStructureItem;
  depth: number;
  selectedSymbolId: string | null;
  onSelectSymbol: (symId: string) => void;
}

function SymbolTreeNode({
  repoId,
  commitSha,
  node,
  depth,
  selectedSymbolId,
  onSelectSymbol,
}: TreeNodeProps) {
  const [expanded, setExpanded] = useState(false);

  const childrenQuery = useQuery({
    queryKey: ["snapshot-children", repoId, commitSha, node.id],
    queryFn: () =>
      fetchSnapshotStructure(repoId, commitSha, 100, 0, {
        parentSymbolVersionId: node.id,
      }),
    enabled: expanded && node.has_children,
  });

  const isSelected = selectedSymbolId === node.id;

  return (
    <div>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 6,
          padding: "5px 8px",
          paddingLeft: 8 + depth * 18,
          borderRadius: 6,
          background: isSelected ? "rgba(56, 189, 248, 0.14)" : "transparent",
          fontSize: 13,
        }}
      >
        {node.has_children ? (
          <button
            type="button"
            className="btn btn-secondary"
            style={{ padding: "2px 4px", minWidth: 22 }}
            aria-label={expanded ? `Collapse ${node.symbol_name}` : `Expand ${node.symbol_name}`}
            aria-expanded={expanded}
            onClick={() => setExpanded((prev) => !prev)}
          >
            {expanded ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
          </button>
        ) : (
          <span style={{ display: "inline-block", width: 22 }} aria-hidden="true" />
        )}
        <button
          type="button"
          onClick={() => onSelectSymbol(node.id)}
          style={{
            background: "transparent",
            border: "none",
            color: "inherit",
            textAlign: "left",
            cursor: "pointer",
            padding: 0,
            flex: 1,
            minWidth: 0,
            overflow: "hidden",
            textOverflow: "ellipsis",
            whiteSpace: "nowrap",
          }}
          className="mono"
          title={node.qualified_address}
        >
          {node.symbol_name}
        </button>
        <span className="subtle" style={{ fontSize: 11 }}>
          {node.symbol_kind}
          {node.is_async ? " async" : ""}
        </span>
        <span className="subtle mono" style={{ fontSize: 11 }}>
          L{node.start_line}–{node.end_line}
        </span>
      </div>
      {expanded && node.has_children ? (
        childrenQuery.isLoading ? (
          <div className="subtle" style={{ paddingLeft: 32 + depth * 18, fontSize: 12 }}>
            Loading children…
          </div>
        ) : childrenQuery.isError ? (
          <div className="subtle" style={{ paddingLeft: 32 + depth * 18, color: "#fecaca" }}>
            Failed to load child symbols.
          </div>
        ) : (
          (childrenQuery.data?.items ?? []).map((child) => (
            <SymbolTreeNode
              key={child.id}
              repoId={repoId}
              commitSha={commitSha}
              node={child}
              depth={depth + 1}
              selectedSymbolId={selectedSymbolId}
              onSelectSymbol={onSelectSymbol}
            />
          ))
        )
      ) : null}
    </div>
  );
}

export function SnapshotExplorerPage() {
  const { repoId = "" } = useParams<{ repoId: string }>();
  const queryClient = useQueryClient();

  const [selectedSha, setSelectedSha] = useState<string | null>(null);
  const [selectedSymbolId, setSelectedSymbolId] = useState<string | null>(null);
  const [selectedEvidenceSha, setSelectedEvidenceSha] = useState<string | null>(null);
  const [treeOffset, setTreeOffset] = useState(0);

  const [syncTargetSha, setSyncTargetSha] = useState("");
  const [syncError, setSyncError] = useState<{ message: string; code?: string } | null>(null);
  const [syncNotice, setSyncNotice] = useState<string | null>(null);
  const [activeSyncJobId, setActiveSyncJobId] = useState<string | null>(null);

  const [diffFromSha, setDiffFromSha] = useState<string>("");
  const [diffToSha, setDiffToSha] = useState<string>("");
  const [diffKindFilter, setDiffKindFilter] = useState<string>("");
  const [includeUnchanged, setIncludeUnchanged] = useState(false);

  const detailQuery = useQuery({
    queryKey: ["repository-detail", repoId],
    queryFn: () => fetchRepositoryDetail(repoId),
    enabled: Boolean(repoId),
  });

  const snapshotsQuery = useQuery({
    queryKey: ["snapshots", repoId],
    queryFn: () => fetchSnapshots(repoId, 50, 0),
    enabled: Boolean(repoId),
  });

  const jobsQuery = useQuery({
    queryKey: ["jobs", 25, 0],
    queryFn: () => fetchJobs(25, 0),
    refetchInterval: activeSyncJobId ? 1500 : false,
    enabled: Boolean(activeSyncJobId),
  });

  // Auto-select current snapshot & sensible diff pair when snapshots load
  useEffect(() => {
    const items = snapshotsQuery.data?.items ?? [];
    const first = items[0];
    if (!first) return;
    if (!selectedSha) {
      const cur = items.find((s) => s.is_current) ?? first;
      setSelectedSha(cur.commit_sha);
    }
    if (!diffToSha) {
      setDiffToSha(first.commit_sha);
    }
    if (!diffFromSha) {
      const prev = items[1] ?? first;
      setDiffFromSha(prev.commit_sha);
    }
  }, [snapshotsQuery.data, selectedSha, diffFromSha, diffToSha]);

  // Clear polling once active sync job reaches terminal status
  useEffect(() => {
    if (!activeSyncJobId) return;
    const job = jobsQuery.data?.items.find((j) => j.id === activeSyncJobId);
    if (!job) return;
    if (["succeeded", "failed", "cancelled"].includes(job.status)) {
      setActiveSyncJobId(null);
      if (job.status === "succeeded") {
        setSyncError(null);
        setSyncNotice(`Sync job ${job.id} succeeded. Updated snapshot history.`);
      } else {
        setSyncNotice(null);
        setSyncError({
          code: job.error_code ?? job.status.toUpperCase(),
          message:
            job.error_message_sanitized ?? `Sync job ended with status '${job.status}'.`,
        });
      }
      void queryClient.invalidateQueries({ queryKey: ["repository-detail", repoId] });
      void queryClient.invalidateQueries({ queryKey: ["snapshots", repoId] });
      void queryClient.invalidateQueries({ queryKey: ["repositories"] });
    }
  }, [activeSyncJobId, jobsQuery.data, queryClient, repoId]);

  const rootsQuery = useQuery({
    queryKey: ["snapshot-roots", repoId, selectedSha, treeOffset],
    queryFn: () =>
      fetchSnapshotStructure(repoId, selectedSha!, 50, treeOffset, { rootsOnly: true }),
    enabled: Boolean(repoId && selectedSha),
  });

  const evidenceQuery = useQuery({
    queryKey: ["symbol-evidence", repoId, selectedEvidenceSha ?? selectedSha, selectedSymbolId],
    queryFn: () =>
      fetchSymbolEvidence(repoId, (selectedEvidenceSha ?? selectedSha)!, selectedSymbolId!),
    enabled: Boolean(repoId && (selectedEvidenceSha ?? selectedSha) && selectedSymbolId),
  });

  const diffQuery = useQuery({
    queryKey: [
      "snapshot-diff",
      repoId,
      diffFromSha,
      diffToSha,
      diffKindFilter,
      includeUnchanged,
    ],
    queryFn: () =>
      fetchSnapshotDiff(repoId, diffFromSha, diffToSha, {
        changeKind: diffKindFilter || undefined,
        includeUnchanged,
        limit: 100,
        offset: 0,
      }),
    enabled: Boolean(repoId && diffFromSha && diffToSha),
  });

  const syncMutation = useMutation({
    mutationFn: () =>
      syncRepository(repoId, {
        commit_or_ref: syncTargetSha.trim(),
        expected_base_sha: detailQuery.data?.resolved_commit_sha ?? undefined,
      }),
    onSuccess: (res) => {
      setSyncError(null);
      setSyncTargetSha("");
      if (res.idempotent_noop) {
        setSyncNotice("Target commit matches current published generation (idempotent no-op).");
      } else if (res.job) {
        setActiveSyncJobId(res.job.id);
        setSyncNotice(`Enqueued incremental sync job ${res.job.id} (${res.job.status}).`);
      }
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    },
    onError: (err) => {
      setSyncNotice(null);
      if (err instanceof ApiError) {
        setSyncError({ code: err.code, message: err.message });
      } else {
        setSyncError({ message: "Failed to enqueue sync job." });
      }
    },
  });

  const snapshots: SnapshotSummary[] = snapshotsQuery.data?.items ?? [];

  const handleSelectSnapshot = (sha: string) => {
    setSelectedSha(sha);
    setTreeOffset(0);
    setSelectedSymbolId(null);
    setSelectedEvidenceSha(null);
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <div style={{ marginBottom: 6 }}>
            <Link to="/repositories" className="subtle" style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
              <ArrowLeft size={14} aria-hidden="true" />
              <span>Back to Repositories</span>
            </Link>
          </div>
          <h1>
            Snapshot Explorer — {detailQuery.data?.name ?? repoId.slice(0, 8)}
          </h1>
          <p className="muted mono" style={{ margin: "4px 0 0", fontSize: 12 }}>
            Current head: {detailQuery.data?.resolved_commit_sha ?? "—"} · gen{" "}
            {detailQuery.data?.current_generation_seq ?? "—"} · manifest{" "}
            {detailQuery.data?.current_manifest_sha256
              ? detailQuery.data.current_manifest_sha256.slice(0, 12) + "…"
              : "—"}
          </p>
        </div>
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => {
            void detailQuery.refetch();
            void snapshotsQuery.refetch();
          }}
        >
          <RefreshCw size={15} aria-hidden="true" />
          <span>Refresh</span>
        </button>
      </div>

      {/* Incremental Sync Card */}
      <div className="card" style={{ marginBottom: 18 }}>
        <div className="card-title">
          <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
            <GitBranch size={16} aria-hidden="true" />
            <span>Incremental First-Parent Sync</span>
          </span>
          <StatusBadge variant="neutral">Phase 03</StatusBadge>
        </div>
        {syncError ? <ErrorAlert message={syncError.message} code={syncError.code} /> : null}
        {syncNotice ? (
          <div className="alert alert-info" role="status">
            {syncNotice}
          </div>
        ) : null}
        <form
          className="diagnostic-form"
          onSubmit={(e) => {
            e.preventDefault();
            if (!syncTargetSha.trim()) {
              setSyncError({ message: "Target 40-char commit SHA is required." });
              return;
            }
            syncMutation.mutate();
          }}
          noValidate
        >
          <div className="form-field" style={{ flex: "1 1 360px" }}>
            <label htmlFor="sync-commit-sha">Target Commit SHA (first-parent descendant)</label>
            <input
              id="sync-commit-sha"
              type="text"
              className="input mono"
              maxLength={255}
              placeholder="40-char SHA-1 commit descendant of current head"
              value={syncTargetSha}
              onChange={(e) => setSyncTargetSha(e.target.value)}
              disabled={syncMutation.isPending || Boolean(activeSyncJobId)}
              required
            />
          </div>
          <button
            type="submit"
            className="btn btn-primary"
            disabled={syncMutation.isPending || Boolean(activeSyncJobId)}
          >
            <GitCommitHorizontal size={15} aria-hidden="true" />
            <span>
              {activeSyncJobId ? "Syncing…" : syncMutation.isPending ? "Submitting…" : "Sync commit"}
            </span>
          </button>
        </form>
      </div>

      {/* Snapshot History Table */}
      <div className="table-wrap" style={{ marginBottom: 18 }}>
        {snapshotsQuery.isLoading ? (
          <div className="empty-state">Loading immutable snapshots…</div>
        ) : snapshotsQuery.isError ? (
          <ErrorAlert message="Failed to load snapshot history." />
        ) : snapshots.length === 0 ? (
          <div className="empty-state">No ready snapshots indexed yet.</div>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Commit SHA</th>
                <th>Gen</th>
                <th>Chain</th>
                <th>Active Symbols</th>
                <th>Reused / Reparsed</th>
                <th>Manifest</th>
                <th>Select</th>
              </tr>
            </thead>
            <tbody>
              {snapshots.map((snap) => (
                <tr key={snap.id}>
                  <td>
                    <div className="mono" title={snap.commit_sha}>
                      {snap.commit_sha.slice(0, 12)}
                      {snap.is_current ? (
                        <span style={{ marginLeft: 8 }}>
                          <StatusBadge variant="ok">current</StatusBadge>
                        </span>
                      ) : (
                        <span style={{ marginLeft: 8 }}>
                          <StatusBadge variant="neutral">historical</StatusBadge>
                        </span>
                      )}
                    </div>
                    <div className="subtle mono" style={{ fontSize: 11 }}>
                      parent: {snap.first_parent_sha ? snap.first_parent_sha.slice(0, 10) : "root"}
                      {snap.intermediate_commits_skipped > 0
                        ? ` (skipped ${snap.intermediate_commits_skipped})`
                        : ""}
                    </div>
                  </td>
                  <td className="mono">#{snap.generation_seq ?? "—"}</td>
                  <td className="mono">
                    {snap.is_on_first_parent_chain
                      ? `fp:${snap.first_parent_index ?? 0}`
                      : "unlinked"}
                  </td>
                  <td className="mono">{snap.active_symbol_count}</td>
                  <td className="mono">
                    {snap.reused_file_count} / {snap.reparsed_file_count}
                  </td>
                  <td className="mono" title={snap.manifest_sha256 ?? ""}>
                    {snap.manifest_sha256 ? snap.manifest_sha256.slice(0, 10) : "—"}
                  </td>
                  <td>
                    <button
                      type="button"
                      className={`btn ${selectedSha === snap.commit_sha ? "btn-primary" : "btn-secondary"}`}
                      onClick={() => handleSelectSnapshot(snap.commit_sha)}
                    >
                      {selectedSha === snap.commit_sha ? "Selected" : "Inspect"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {/* Tree Explorer + Source Evidence Viewer */}
      {selectedSha ? (
        <div
          className="card"
          style={{
            marginBottom: 18,
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))",
            gap: 16,
          }}
        >
          <div style={{ minWidth: 0 }}>
            <div className="card-title">
              <span>Structural Hierarchy</span>
              <span className="subtle mono">{selectedSha.slice(0, 12)}</span>
            </div>
            {rootsQuery.isLoading ? (
              <div className="muted">Loading modules…</div>
            ) : rootsQuery.isError ? (
              <ErrorAlert message="Failed to load snapshot hierarchy." />
            ) : (
              <div style={{ maxHeight: 380, overflowY: "auto" }}>
                {(rootsQuery.data?.items ?? []).map((node) => (
                  <SymbolTreeNode
                    key={node.id}
                    repoId={repoId}
                    commitSha={selectedSha}
                    node={node}
                    depth={0}
                    selectedSymbolId={selectedSymbolId}
                    onSelectSymbol={(sid) => {
                      setSelectedEvidenceSha(selectedSha);
                      setSelectedSymbolId(sid);
                    }}
                  />
                ))}
                {(rootsQuery.data?.total ?? 0) > 50 ? (
                  <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={treeOffset === 0}
                      onClick={() => setTreeOffset((o) => Math.max(0, o - 50))}
                    >
                      Prev
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={treeOffset + 50 >= (rootsQuery.data?.total ?? 0)}
                      onClick={() => setTreeOffset((o) => o + 50)}
                    >
                      Next
                    </button>
                  </div>
                ) : null}
              </div>
            )}
          </div>

          <div style={{ minWidth: 0 }}>
            <div className="card-title">
              <span>Verified Source Evidence</span>
              <span className="subtle mono">
                {(selectedEvidenceSha ?? selectedSha).slice(0, 12)}
              </span>
            </div>
            {!selectedSymbolId ? (
              <div className="subtle">
                Select any symbol from the hierarchy or diff table to inspect immutable source
                evidence.
              </div>
            ) : evidenceQuery.isLoading ? (
              <div className="muted">Verifying SHA-256 slice…</div>
            ) : evidenceQuery.isError ? (
              <ErrorAlert message="Could not load verified source evidence for symbol." />
            ) : evidenceQuery.data ? (
              <div>
                <div className="subtle mono" style={{ fontSize: 11, marginBottom: 6, lineHeight: 1.5 }}>
                  <div>
                    <strong>{evidenceQuery.data.qualified_address}</strong> (
                    {evidenceQuery.data.symbol_kind})
                  </div>
                  <div>
                    commit={evidenceQuery.data.commit_sha.slice(0, 12)} · gen=#
                    {evidenceQuery.data.generation_seq ?? "—"} · lines=
                    {evidenceQuery.data.start_line}–{evidenceQuery.data.end_line} · bytes=[
                    {evidenceQuery.data.start_byte}, {evidenceQuery.data.end_byte})
                  </div>
                  <div>
                    sv={evidenceQuery.data.symbol_version_id} · ln=
                    {evidenceQuery.data.lineage_id}
                  </div>
                  <div>
                    body_sha256={evidenceQuery.data.body_hash.slice(0, 16)}… · hash_verified=
                    <strong>{String(evidenceQuery.data.hash_verified)}</strong>
                  </div>
                </div>
                <pre className="result-pre" style={{ maxHeight: 300, overflow: "auto" }}>
                  <code>{evidenceQuery.data.source_text}</code>
                </pre>
              </div>
            ) : null}
          </div>
        </div>
      ) : null}

      {/* Structural Diff Panel */}
      <div className="card">
        <div className="card-title">
          <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
            <GitCompare size={16} aria-hidden="true" />
            <span>Structural Diff & Lineage Comparison</span>
          </span>
          {diffQuery.data ? (
            <StatusBadge variant="neutral">{diffQuery.data.diff_source}</StatusBadge>
          ) : null}
        </div>

        <div className="diagnostic-form" style={{ marginBottom: 14 }}>
          <div className="form-field" style={{ flex: "1 1 200px" }}>
            <label htmlFor="diff-from-select">From Snapshot (base)</label>
            <select
              id="diff-from-select"
              className="select mono"
              value={diffFromSha}
              onChange={(e) => setDiffFromSha(e.target.value)}
            >
              {snapshots.map((s) => (
                <option key={s.id} value={s.commit_sha}>
                  {s.commit_sha.slice(0, 12)} (gen #{s.generation_seq ?? "—"})
                </option>
              ))}
            </select>
          </div>
          <div className="form-field" style={{ flex: "1 1 200px" }}>
            <label htmlFor="diff-to-select">To Snapshot (target)</label>
            <select
              id="diff-to-select"
              className="select mono"
              value={diffToSha}
              onChange={(e) => setDiffToSha(e.target.value)}
            >
              {snapshots.map((s) => (
                <option key={s.id} value={s.commit_sha}>
                  {s.commit_sha.slice(0, 12)} (gen #{s.generation_seq ?? "—"})
                </option>
              ))}
            </select>
          </div>
          <div className="form-field" style={{ flex: "0 0 190px" }}>
            <label htmlFor="diff-kind-filter">Change Kind Filter</label>
            <select
              id="diff-kind-filter"
              className="select"
              value={diffKindFilter}
              onChange={(e) => setDiffKindFilter(e.target.value)}
            >
              <option value="">All changes</option>
              <option value="added">added</option>
              <option value="modified">modified</option>
              <option value="moved">moved</option>
              <option value="renamed">renamed</option>
              <option value="moved_and_renamed">moved_and_renamed</option>
              <option value="renamed_or_moved_fuzzy">renamed_or_moved_fuzzy</option>
              <option value="deleted">deleted</option>
              <option value="ambiguous_match">ambiguous_match</option>
              <option value="indeterminate">indeterminate</option>
              <option value="unchanged">unchanged</option>
            </select>
          </div>
          <label
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
              fontSize: 13,
              paddingBottom: 10,
            }}
          >
            <input
              type="checkbox"
              checked={includeUnchanged}
              onChange={(e) => setIncludeUnchanged(e.target.checked)}
            />
            <span>Include unchanged</span>
          </label>
        </div>

        {diffQuery.isError ? (
          <ErrorAlert
            message={
              diffQuery.error instanceof ApiError
                ? diffQuery.error.message
                : "Failed to load structural diff."
            }
            code={diffQuery.error instanceof ApiError ? diffQuery.error.code : undefined}
          />
        ) : diffQuery.data ? (
          <>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 12 }}>
              {Object.entries(diffQuery.data.counts_by_kind).map(([k, cnt]) => (
                <StatusBadge key={k} variant={changeVariant(k)}>
                  {k}: {cnt}
                </StatusBadge>
              ))}
            </div>
            <div className="table-wrap" style={{ maxHeight: 360, overflowY: "auto" }}>
              <table>
                <thead>
                  <tr>
                    <th>Kind</th>
                    <th>Old Address</th>
                    <th>New Address</th>
                    <th>Rule / Score</th>
                    <th>Evidence</th>
                  </tr>
                </thead>
                <tbody>
                  {diffQuery.data.items.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="subtle" style={{ textAlign: "center", padding: 18 }}>
                        No changes match the selected filter.
                      </td>
                    </tr>
                  ) : (
                    diffQuery.data.items.map((item, idx) => (
                      <tr key={`${item.change_kind}-${item.old_symbol_version_id ?? ""}-${item.new_symbol_version_id ?? ""}-${idx}`}>
                        <td>
                          <StatusBadge variant={changeVariant(item.change_kind)}>
                            {item.change_kind}
                          </StatusBadge>
                          {item.is_ambiguous ? (
                            <div className="subtle" style={{ fontSize: 11, marginTop: 2 }}>
                              ambiguous
                            </div>
                          ) : null}
                        </td>
                        <td className="mono" style={{ fontSize: 12 }}>
                          {item.old_address ?? "—"}
                        </td>
                        <td className="mono" style={{ fontSize: 12 }}>
                          {item.new_address ?? "—"}
                        </td>
                        <td className="mono" style={{ fontSize: 11 }}>
                          <div>{item.match_rule}</div>
                          {item.match_score !== null && item.match_score !== undefined ? (
                            <div className="subtle">raw={item.match_score}</div>
                          ) : null}
                        </td>
                        <td>
                          <div style={{ display: "flex", gap: 6 }}>
                            {item.old_symbol_version_id ? (
                              <button
                                type="button"
                                className="btn btn-secondary"
                                style={{ padding: "3px 8px", fontSize: 11 }}
                                onClick={() => {
                                  setSelectedEvidenceSha(diffFromSha);
                                  setSelectedSymbolId(item.old_symbol_version_id!);
                                }}
                              >
                                Old
                              </button>
                            ) : null}
                            {item.new_symbol_version_id ? (
                              <button
                                type="button"
                                className="btn btn-secondary"
                                style={{ padding: "3px 8px", fontSize: 11 }}
                                onClick={() => {
                                  setSelectedEvidenceSha(diffToSha);
                                  setSelectedSymbolId(item.new_symbol_version_id!);
                                }}
                              >
                                New
                              </button>
                            ) : null}
                          </div>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </>
        ) : null}
      </div>
    </div>
  );
}
