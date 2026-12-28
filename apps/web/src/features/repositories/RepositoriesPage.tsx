import React, { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Code2, Copy, FolderGit2, GitCompare, Plus, RefreshCw, Trash2 } from "lucide-react";
import {
  ApiError,
  deleteRepository,
  fetchRepositories,
  fetchRepositoryDetail,
  fetchSnapshotStructure,
  fetchSymbolEvidence,
  registerRepository,
  type RepositorySummary,
} from "../../api/client";
import { ErrorAlert } from "../../components/ErrorAlert";
import { StatusBadge } from "../../components/StatusBadge";

function statusVariant(status: string): "ok" | "warn" | "err" | "neutral" {
  switch (status) {
    case "ready":
      return "ok";
    case "pending":
      return "warn";
    case "error":
      return "err";
    default:
      return "neutral";
  }
}

function readNum(summary: Record<string, unknown> | null | undefined, key: string): string {
  if (!summary) return "—";
  const val = summary[key];
  return typeof val === "number" ? String(val) : "—";
}

export function RepositoriesPage() {
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [originKind, setOriginKind] = useState<"https_allowlisted" | "local_fixture">(
    "https_allowlisted",
  );
  const [originUrl, setOriginUrl] = useState("https://github.com/pytest-dev/pluggy");
  const [commitSha, setCommitSha] = useState("");
  const [allowTraining, setAllowTraining] = useState(false);
  const [formError, setFormError] = useState<{ message: string; code?: string } | null>(null);
  const [lastJobNotice, setLastJobNotice] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<RepositorySummary | null>(null);
  const [deleteConfirmName, setDeleteConfirmName] = useState("");

  const [selectedRepo, setSelectedRepo] = useState<RepositorySummary | null>(null);
  const [selectedSymbolId, setSelectedSymbolId] = useState<string | null>(null);

  const query = useQuery({
    queryKey: ["repositories", 25, 0],
    queryFn: () => fetchRepositories(25, 0),
    refetchInterval: (q) => {
      const items = q.state.data?.items ?? [];
      return items.some((r) => r.ingestion_status === "pending") ? 2000 : false;
    },
  });

  const detailQuery = useQuery({
    queryKey: ["repository-detail", selectedRepo?.id],
    queryFn: () => fetchRepositoryDetail(selectedRepo!.id),
    enabled: Boolean(selectedRepo?.id),
  });

  const structureQuery = useQuery({
    queryKey: [
      "snapshot-structure",
      selectedRepo?.id,
      selectedRepo?.resolved_commit_sha,
    ],
    queryFn: () =>
      fetchSnapshotStructure(selectedRepo!.id, selectedRepo!.resolved_commit_sha!, 100, 0),
    enabled: Boolean(selectedRepo?.id && selectedRepo?.resolved_commit_sha),
  });

  const evidenceQuery = useQuery({
    queryKey: [
      "symbol-evidence",
      selectedRepo?.id,
      selectedRepo?.resolved_commit_sha,
      selectedSymbolId,
    ],
    queryFn: () =>
      fetchSymbolEvidence(
        selectedRepo!.id,
        selectedRepo!.resolved_commit_sha!,
        selectedSymbolId!,
      ),
    enabled: Boolean(
      selectedRepo?.id && selectedRepo?.resolved_commit_sha && selectedSymbolId,
    ),
  });

  const registerMutation = useMutation({
    mutationFn: () =>
      registerRepository({
        name: name.trim(),
        origin_kind: originKind,
        origin_url: originUrl.trim(),
        commit_or_ref: commitSha.trim(),
        allow_parametric_training: allowTraining,
      }),
    onSuccess: (res) => {
      setFormError(null);
      setLastJobNotice(
        `Enqueued ingestion job ${res.job.id} for '${res.repository.name}' (${res.job.status}).`,
      );
      setName("");
      setCommitSha("");
      setAllowTraining(false);
      void queryClient.invalidateQueries({ queryKey: ["repositories"] });
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    },
    onError: (err) => {
      setLastJobNotice(null);
      if (err instanceof ApiError) {
        setFormError({ message: err.message, code: err.code });
      } else {
        setFormError({ message: "Failed to register repository." });
      }
    },
  });

  const deleteMutation = useMutation({
    mutationFn: () => deleteRepository(deleteTarget!.id, deleteConfirmName.trim()),
    onSuccess: (res) => {
      setFormError(null);
      setDeleteTarget(null);
      setDeleteConfirmName("");
      setSelectedRepo(null);
      setLastJobNotice(
        `Repository deleted from active catalog. ${String(res.retention_note ?? "")}`,
      );
      void queryClient.invalidateQueries({ queryKey: ["repositories"] });
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    },
    onError: (err) => {
      setFormError(
        err instanceof ApiError
          ? { message: err.message, code: err.code }
          : { message: "Failed to delete repository." },
      );
      setDeleteTarget(null);
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !originUrl.trim() || !commitSha.trim()) {
      setFormError({ message: "Name, origin, and exact 40-char commit SHA are required." });
      return;
    }
    registerMutation.mutate();
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Repositories</h1>
          <p className="muted" style={{ margin: "4px 0 0" }}>
            Register allowlisted HTTPS repositories (or trusted dev fixture when enabled) at an
            exact immutable commit SHA for hardened Tree-sitter parsing.
          </p>
        </div>
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => void query.refetch()}
          disabled={query.isFetching}
        >
          <RefreshCw size={15} aria-hidden="true" />
          <span>Refresh</span>
        </button>
      </div>

      <div className="card" style={{ marginBottom: 18 }}>
        <div className="card-title">
          <span>Register & Ingest Repository</span>
          <StatusBadge variant="neutral">Phase 02</StatusBadge>
        </div>
        {formError ? <ErrorAlert message={formError.message} code={formError.code} /> : null}
        {lastJobNotice ? (
          <div className="alert alert-info" role="status">
            {lastJobNotice}
          </div>
        ) : null}

        <form onSubmit={handleSubmit} className="diagnostic-form" noValidate>
          <div className="form-field" style={{ flex: "1 1 160px" }}>
            <label htmlFor="repo-name">Repository Name</label>
            <input
              id="repo-name"
              type="text"
              className="input"
              maxLength={120}
              placeholder="e.g. pluggy-sample"
              value={name}
              onChange={(e) => setName(e.target.value)}
              disabled={registerMutation.isPending}
              required
            />
          </div>

          <div className="form-field" style={{ flex: "0 0 185px" }}>
            <label htmlFor="repo-origin-kind">Origin Kind</label>
            <select
              id="repo-origin-kind"
              className="select"
              value={originKind}
              onChange={(e) => {
                const next = e.target.value as "https_allowlisted" | "local_fixture";
                setOriginKind(next);
                setOriginUrl(
                  next === "local_fixture"
                    ? "stratum-fixture-py"
                    : "https://github.com/pytest-dev/pluggy",
                );
              }}
              disabled={registerMutation.isPending}
            >
              <option value="https_allowlisted">Allowlisted HTTPS</option>
              <option value="local_fixture">Trusted Fixture (dev/test)</option>
            </select>
          </div>

          <div className="form-field" style={{ flex: "2 1 250px" }}>
            <label htmlFor="repo-origin-url">
              {originKind === "local_fixture" ? "Logical Fixture ID" : "Origin HTTPS URL"}
            </label>
            <input
              id="repo-origin-url"
              type="text"
              className="input mono"
              maxLength={512}
              value={originUrl}
              onChange={(e) => setOriginUrl(e.target.value)}
              disabled={registerMutation.isPending}
              required
            />
          </div>

          <div className="form-field" style={{ flex: "2 1 280px" }}>
            <label htmlFor="repo-commit-sha">Exact Commit SHA (40 hex)</label>
            <input
              id="repo-commit-sha"
              type="text"
              className="input mono"
              maxLength={255}
              placeholder="0484f3b0ac17c056a1ddcb0edf1cde924146b63f"
              value={commitSha}
              onChange={(e) => setCommitSha(e.target.value)}
              disabled={registerMutation.isPending}
              required
            />
          </div>

          <label
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
              fontSize: 12,
              paddingBottom: 10,
            }}
          >
            <input
              type="checkbox"
              checked={allowTraining}
              onChange={(e) => setAllowTraining(e.target.checked)}
              disabled={registerMutation.isPending}
            />
            <span>Consent to parametric training</span>
          </label>

          <button
            type="submit"
            className="btn btn-primary"
            disabled={registerMutation.isPending}
          >
            <Plus size={15} aria-hidden="true" />
            <span>{registerMutation.isPending ? "Submitting…" : "Register & ingest"}</span>
          </button>
        </form>
      </div>

      {query.isError ? (
        <ErrorAlert message="Failed to load repositories from /api/v1/repositories." />
      ) : null}

      <div className="table-wrap" style={{ marginBottom: 18 }}>
        {query.isLoading ? (
          <div className="empty-state">Loading authorized repositories…</div>
        ) : !query.data || query.data.items.length === 0 ? (
          <div className="empty-state">
            <FolderGit2
              size={30}
              aria-hidden="true"
              style={{ opacity: 0.45, marginBottom: 10 }}
            />
            <div style={{ fontWeight: 600, marginBottom: 4 }}>No repositories registered</div>
            <div className="subtle">
              Register an allowlisted HTTPS origin above or inspect the Jobs Monitor for ingestion
              status.
            </div>
          </div>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Repository</th>
                <th>Origin / License</th>
                <th>Pinned Commit</th>
                <th>Status</th>
                <th>Parsed / Partial / Excluded</th>
                <th>Symbols</th>
                <th>Inspect</th>
              </tr>
            </thead>
            <tbody>
              {query.data.items.map((repo) => {
                const s = (repo.parse_summary ?? null) as Record<string, unknown> | null;
                return (
                  <tr key={repo.id}>
                    <td>
                      <div style={{ fontWeight: 600 }}>{repo.name}</div>
                      <div className="subtle mono">{repo.id.slice(0, 8)}…</div>
                    </td>
                    <td>
                      <div className="mono" style={{ fontSize: 12 }}>
                        {repo.normalized_origin_url}
                      </div>
                      <div className="subtle">
                        {repo.origin_kind} · {repo.license_id ?? "—"}
                      </div>
                    </td>
                    <td className="mono">
                      {repo.resolved_commit_sha ? (
                        <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                          <span title={repo.resolved_commit_sha}>
                            {repo.resolved_commit_sha.slice(0, 12)}
                          </span>
                          <button
                            type="button"
                            className="btn btn-secondary"
                            style={{ padding: "2px 6px", fontSize: 11 }}
                            aria-label={`Copy full commit SHA for ${repo.name}`}
                            onClick={() =>
                              void navigator.clipboard?.writeText(repo.resolved_commit_sha!)
                            }
                          >
                            <Copy size={11} aria-hidden="true" />
                          </button>
                        </span>
                      ) : (
                        "pending"
                      )}
                    </td>
                    <td>
                      <StatusBadge variant={statusVariant(repo.ingestion_status)}>
                        {repo.ingestion_status}
                      </StatusBadge>
                      {repo.last_error_code ? (
                        <div className="subtle" style={{ color: "#fecaca", marginTop: 4 }}>
                          [{repo.last_error_code}] {repo.last_error_message_sanitized}
                        </div>
                      ) : null}
                    </td>
                    <td className="mono">
                      {readNum(s, "parsed_files")} / {readNum(s, "partial_files")} /{" "}
                      {readNum(s, "excluded_files")}
                    </td>
                    <td className="mono">{readNum(s, "symbol_count")}</td>
                    <td>
                      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          disabled={!repo.resolved_commit_sha}
                          onClick={() => {
                            setSelectedRepo(repo);
                            setSelectedSymbolId(null);
                          }}
                        >
                          <Code2 size={14} aria-hidden="true" />
                          <span>Inspect</span>
                        </button>
                        {repo.resolved_commit_sha ? (
                          <Link
                            to={`/repositories/${repo.id}/snapshots`}
                            className="btn btn-secondary"
                            style={{ textDecoration: "none" }}
                          >
                            <GitCompare size={14} aria-hidden="true" />
                            <span>Snapshots</span>
                          </Link>
                        ) : null}
                        <button
                          type="button"
                          className="btn btn-danger"
                          style={{ padding: "4px 8px", fontSize: 12 }}
                          aria-label={`Delete repository ${repo.name}`}
                          onClick={() => {
                            setDeleteConfirmName("");
                            setDeleteTarget(repo);
                          }}
                        >
                          <Trash2 size={13} aria-hidden="true" />
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>

      {selectedRepo ? (
        <div className="card">
          <div className="card-title">
            <span>
              Structure Preview — <strong>{selectedRepo.name}</strong>{" "}
              <span className="mono subtle">({selectedRepo.resolved_commit_sha})</span>
            </span>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => {
                setSelectedRepo(null);
                setSelectedSymbolId(null);
              }}
            >
              Close
            </button>
          </div>

          {detailQuery.data?.excluded_or_error_files &&
          detailQuery.data.excluded_or_error_files.length > 0 ? (
            <div className="subtle" style={{ marginBottom: 12 }}>
              Exclusions / partial / errors:{" "}
              {detailQuery.data.excluded_or_error_files.length} file(s) (showing up to 100 from
              backend).
            </div>
          ) : null}

          {structureQuery.isLoading ? (
            <div className="muted">Loading parsed symbols…</div>
          ) : structureQuery.isError ? (
            <ErrorAlert message="Could not load snapshot structure." />
          ) : (
            <div className="table-wrap" style={{ marginBottom: 14, maxHeight: 340, overflowY: "auto" }}>
              <table>
                <thead>
                  <tr>
                    <th>Qualified Address</th>
                    <th>Kind</th>
                    <th>Lines</th>
                    <th>Parse</th>
                    <th>Evidence</th>
                  </tr>
                </thead>
                <tbody>
                  {(structureQuery.data?.items ?? []).map((sym) => (
                    <tr key={sym.id}>
                      <td className="mono">{sym.qualified_address}</td>
                      <td>
                        {sym.symbol_kind}
                        {sym.is_async ? " (async)" : ""}
                      </td>
                      <td className="mono">
                        {sym.start_line}–{sym.end_line}
                      </td>
                      <td>
                        <StatusBadge variant={sym.parse_status === "ok" ? "ok" : "warn"}>
                          {sym.parse_status}
                        </StatusBadge>
                      </td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          onClick={() => setSelectedSymbolId(sym.id)}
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
            <div>
              {evidenceQuery.isLoading ? (
                <div className="muted">Loading verified source evidence…</div>
              ) : evidenceQuery.isError ? (
                <ErrorAlert message="Failed to load verified source evidence." />
              ) : evidenceQuery.data ? (
                <div>
                  <div className="subtle mono" style={{ marginBottom: 6 }}>
                    {evidenceQuery.data.file_path}:{evidenceQuery.data.start_line}-
                    {evidenceQuery.data.end_line} · body_sha256={evidenceQuery.data.body_hash.slice(0, 16)}… ·
                    hash_verified={String(evidenceQuery.data.hash_verified)}
                  </div>
                  <pre className="result-pre">{evidenceQuery.data.source_text}</pre>
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}
      {deleteTarget ? (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-labelledby="delete-repo-modal-title"
        >
          <div className="card modal-card">
            <h2 id="delete-repo-modal-title" style={{ marginTop: 0, fontSize: 18 }}>
              Confirm Repository Deletion
            </h2>
            <p className="muted" style={{ fontSize: 13 }}>
              Type <strong className="mono">{deleteTarget.name}</strong> to remove it from the
              active catalog and cancel queued jobs. Retrieval deletion does{" "}
              <strong>not</strong> erase memorized information from previously trained model
              weights.
            </p>
            <div className="form-field" style={{ marginBottom: 14 }}>
              <label htmlFor="delete-repo-confirm">Repository name</label>
              <input
                id="delete-repo-confirm"
                type="text"
                className="input mono"
                value={deleteConfirmName}
                onChange={(e) => setDeleteConfirmName(e.target.value)}
              />
            </div>
            <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setDeleteTarget(null)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-danger"
                disabled={
                  deleteConfirmName.trim() !== deleteTarget.name || deleteMutation.isPending
                }
                onClick={() => deleteMutation.mutate()}
              >
                {deleteMutation.isPending ? "Deleting…" : "Confirm Delete"}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
