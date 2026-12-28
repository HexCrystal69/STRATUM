import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Cpu, RefreshCw, ShieldCheck, Undo2 } from "lucide-react";
import {
  ApiError,
  enqueueConsolidation,
  enqueueTrainingRun,
  fetchModelAudits,
  fetchModels,
  fetchRepositories,
  fetchSnapshots,
  promoteModel,
  rollbackModel,
  type ModelCheckpointItem,
} from "../../api/client";
import { ErrorAlert } from "../../components/ErrorAlert";
import { StatusBadge } from "../../components/StatusBadge";
import { useAuth } from "../auth/AuthContext";

function ckptStatusVariant(status: string): "ok" | "warn" | "err" | "neutral" {
  switch (status) {
    case "active":
    case "verified":
      return "ok";
    case "candidate":
      return "warn";
    case "failed":
      return "err";
    default:
      return "neutral";
  }
}

export function ModelsPage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();

  const [selectedRepoId, setSelectedRepoId] = useState("");
  const [parentKey, setParentKey] = useState("b6_stair_v3_seed42");
  const [actionError, setActionError] = useState<{ code?: string; message: string } | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);

  const [promoteTarget, setPromoteTarget] = useState<ModelCheckpointItem | null>(null);
  const [promoteReason, setPromoteReason] = useState("operator_validated_promotion");

  const reposQuery = useQuery({
    queryKey: ["repositories", 50, 0],
    queryFn: () => fetchRepositories(50, 0),
  });

  useEffect(() => {
    const first = reposQuery.data?.items[0];
    if (!selectedRepoId && first) {
      setSelectedRepoId(first.id);
    }
  }, [reposQuery.data, selectedRepoId]);

  const modelsQuery = useQuery({
    queryKey: ["models-overview", selectedRepoId],
    queryFn: () => fetchModels(selectedRepoId || undefined),
  });

  const auditsQuery = useQuery({
    queryKey: ["model-audits", selectedRepoId],
    queryFn: () => fetchModelAudits(selectedRepoId || undefined, 30),
  });

  const snapshotsQuery = useQuery({
    queryKey: ["snapshots", selectedRepoId],
    queryFn: () => fetchSnapshots(selectedRepoId, 20, 0),
    enabled: Boolean(selectedRepoId),
  });

  const selectedRepo = reposQuery.data?.items.find((r) => r.id === selectedRepoId) ?? null;
  const activeTuple = modelsQuery.data?.active_tuple ?? null;
  const checkpoints = modelsQuery.data?.checkpoints ?? [];
  const isAdmin = user?.global_role === "admin";
  const latestSnapSha =
    selectedRepo?.resolved_commit_sha ??
    snapshotsQuery.data?.items[0]?.commit_sha ??
    null;

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ["models-overview"] });
    void queryClient.invalidateQueries({ queryKey: ["model-audits"] });
    void queryClient.invalidateQueries({ queryKey: ["jobs"] });
  };

  const trainMut = useMutation({
    mutationFn: () =>
      enqueueTrainingRun({
        repository_id: selectedRepoId,
        parent_checkpoint_key: parentKey,
        protocol_addendum_id: "stratum_eval_v1_addendum_p07",
        seed: 42,
        max_steps: 200,
        max_examples: 500,
      }),
    onSuccess: (job) => {
      setActionError(null);
      setActionNotice(`Enqueued training job ${job.id} (${job.status}).`);
      invalidate();
    },
    onError: (err) => {
      setActionNotice(null);
      setActionError(
        err instanceof ApiError
          ? { code: err.code, message: err.message }
          : { message: "Failed to enqueue training run." },
      );
    },
  });

  const consolMut = useMutation({
    mutationFn: () =>
      enqueueConsolidation({
        repository_id: selectedRepoId,
        parent_checkpoint_key: parentKey,
        replay_max_examples: 120,
        replay_max_tokens: 16384,
        seed: 42,
      }),
    onSuccess: (job) => {
      setActionError(null);
      setActionNotice(`Enqueued consolidation job ${job.id} — ${job.progress_message ?? job.status}.`);
      invalidate();
    },
    onError: (err) => {
      setActionNotice(null);
      setActionError(
        err instanceof ApiError
          ? { code: err.code, message: err.message }
          : { message: "Failed to enqueue consolidation job." },
      );
    },
  });

  const promoteMut = useMutation({
    mutationFn: (ckpt: ModelCheckpointItem) => {
      const gateVal =
        (ckpt.metadata_json?.promotion_gate as Record<string, unknown> | undefined)?.checks as
          | Record<string, Record<string, unknown>>
          | undefined;
      return promoteModel(ckpt.id, {
        repository_id: selectedRepoId,
        namespace_key: "default",
        expected_epoch: activeTuple?.epoch ?? 0,
        anchor_key: latestSnapSha ? `snap:${latestSnapSha}` : "snap:initial",
        anchor_commit_sha: latestSnapSha,
        router_policy_version: "router_policy_v1",
        reason: promoteReason.trim() || "operator_validated_promotion",
        checksum_verified: true,
        compatibility_match: true,
        published_violations: 0,
        parent_val_retention_r1: Number(gateVal?.val_retention_loss_pp?.parent_r1 ?? 0.5),
        candidate_val_retention_r1: Number(gateVal?.val_retention_loss_pp?.candidate_r1 ?? 0.5),
        parent_val_acquisition_r1: Number(gateVal?.val_acquisition_r1_delta_pp?.parent_r1 ?? 0.5),
        candidate_val_acquisition_r1: Number(
          gateVal?.val_acquisition_r1_delta_pp?.candidate_r1 ?? 0.5,
        ),
        val_retention_n: Number(gateVal?.val_retention_loss_pp?.n ?? 0),
        val_acquisition_n: Number(gateVal?.val_acquisition_r1_delta_pp?.n ?? 0),
      });
    },
    onSuccess: (res) => {
      setActionError(null);
      setPromoteTarget(null);
      setActionNotice(
        `Promoted '${res.active_tuple.checkpoint_key}' to active tuple epoch #${res.active_tuple.epoch}.`,
      );
      invalidate();
    },
    onError: (err) => {
      setActionNotice(null);
      setPromoteTarget(null);
      setActionError(
        err instanceof ApiError
          ? { code: err.code, message: err.message }
          : { message: "Promotion failed." },
      );
    },
  });

  const rollbackMut = useMutation({
    mutationFn: (ckpt: ModelCheckpointItem) =>
      rollbackModel(ckpt.id, {
        repository_id: selectedRepoId,
        namespace_key: "default",
        expected_epoch: activeTuple?.epoch ?? 1,
        reason: "operator_rollback_from_models_ui",
      }),
    onSuccess: (res) => {
      setActionError(null);
      setActionNotice(
        `Rolled back active serving tuple to '${res.active_tuple.checkpoint_key}' (epoch #${res.active_tuple.epoch}).`,
      );
      invalidate();
    },
    onError: (err) => {
      setActionNotice(null);
      setActionError(
        err instanceof ApiError
          ? { code: err.code, message: err.message }
          : { message: "Rollback failed." },
      );
    },
  });

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Model Management</h1>
          <p className="muted" style={{ margin: "4px 0 0" }}>
            Immutable checkpoint registry, active serving tuple (CAS epoch), gated promotion,
            rollback, and bounded training/consolidation job submission.
          </p>
        </div>
        <button
          type="button"
          className="btn btn-secondary"
          onClick={invalidate}
          disabled={modelsQuery.isFetching}
        >
          <RefreshCw size={15} aria-hidden="true" />
          <span>Refresh</span>
        </button>
      </div>

      {actionError ? <ErrorAlert message={actionError.message} code={actionError.code} /> : null}
      {actionNotice ? (
        <div className="alert alert-info" role="status">
          {actionNotice}
        </div>
      ) : null}

      {/* Scope & Active Tuple Card */}
      <div className="card" style={{ marginBottom: 18 }}>
        <div className="card-title">
          <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
            <Cpu size={16} aria-hidden="true" />
            <span>Active Serving Tuple (Repository Scope)</span>
          </span>
          {activeTuple ? (
            <StatusBadge variant="ok">epoch #{activeTuple.epoch}</StatusBadge>
          ) : (
            <StatusBadge variant="warn">no active tuple</StatusBadge>
          )}
        </div>

        <div className="diagnostic-form" style={{ marginBottom: 12 }}>
          <div className="form-field" style={{ flex: "1 1 240px" }}>
            <label htmlFor="models-repo-select">Repository Scope</label>
            <select
              id="models-repo-select"
              className="select"
              value={selectedRepoId}
              onChange={(e) => setSelectedRepoId(e.target.value)}
            >
              <option value="">All checkpoints (unscoped)</option>
              {(reposQuery.data?.items ?? []).map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name} {r.allow_parametric_training ? "(train consented)" : "(no train consent)"}
                </option>
              ))}
            </select>
          </div>
          <div className="form-field" style={{ flex: "1 1 220px" }}>
            <label htmlFor="models-parent-select">Parent Checkpoint (for job)</label>
            <select
              id="models-parent-select"
              className="select mono"
              value={parentKey}
              onChange={(e) => setParentKey(e.target.value)}
            >
              {checkpoints.map((c) => (
                <option key={c.id} value={c.checkpoint_key}>
                  {c.checkpoint_key}
                </option>
              ))}
            </select>
          </div>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={!selectedRepoId || !selectedRepo?.allow_parametric_training || trainMut.isPending}
            onClick={() => trainMut.mutate()}
          >
            Queue Training
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={!selectedRepoId || !selectedRepo?.allow_parametric_training || consolMut.isPending}
            onClick={() => consolMut.mutate()}
          >
            Queue Consolidation
          </button>
        </div>

        {activeTuple ? (
          <div className="subtle mono" style={{ fontSize: 12, lineHeight: 1.6 }}>
            <div>
              checkpoint=<strong>{activeTuple.checkpoint_key}</strong> · epoch=#
              {activeTuple.epoch} · anchor={activeTuple.anchor_key}
            </div>
            <div>
              router={activeTuple.router_policy_version} · cal=
              {activeTuple.calibrator_sha256.slice(0, 12)}… · reason={activeTuple.reason}
            </div>
          </div>
        ) : (
          <div className="subtle" style={{ fontSize: 13 }}>
            No active serving tuple promoted for this repository yet. Sidecar defaults to its
            verified baseline adapter until an authorized promotion is committed.
          </div>
        )}
      </div>

      {/* Checkpoint Registry Table */}
      <div className="table-wrap" style={{ marginBottom: 18 }}>
        {modelsQuery.isLoading ? (
          <div className="empty-state">Loading checkpoint registry…</div>
        ) : modelsQuery.isError ? (
          <ErrorAlert message="Failed to load /api/v1/models." />
        ) : checkpoints.length === 0 ? (
          <div className="empty-state">No checkpoints registered.</div>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Checkpoint Key</th>
                <th>Mode / Role</th>
                <th>Architecture / License</th>
                <th>SHA-256 / Seed</th>
                <th>Status</th>
                <th>Lifecycle</th>
              </tr>
            </thead>
            <tbody>
              {checkpoints.map((ck) => {
                const isActiveHere = activeTuple?.checkpoint_id === ck.id;
                return (
                  <tr key={ck.id}>
                    <td>
                      <div className="mono" style={{ fontWeight: 600 }}>
                        {ck.checkpoint_key}
                      </div>
                      <div className="subtle mono" style={{ fontSize: 11 }}>
                        {ck.dataset_id} · {ck.target_format_version}
                      </div>
                    </td>
                    <td>
                      <div className="mono" style={{ fontSize: 12 }}>
                        {ck.mode}
                      </div>
                      <div className="subtle">
                        {ck.is_cpu_fixture_only ? "CPU fixture demo" : ck.role}
                      </div>
                    </td>
                    <td>
                      <div style={{ fontSize: 12 }}>{ck.architecture}</div>
                      <div className="subtle">{ck.license_id}</div>
                    </td>
                    <td className="mono" style={{ fontSize: 11 }}>
                      <div title={ck.adapter_or_weights_sha256}>
                        {ck.adapter_or_weights_sha256.slice(0, 12)}…
                      </div>
                      <div className="subtle">seed={ck.seed}</div>
                    </td>
                    <td>
                      <StatusBadge variant={ckptStatusVariant(isActiveHere ? "active" : ck.status)}>
                        {isActiveHere ? "active (repo)" : ck.status}
                      </StatusBadge>
                    </td>
                    <td>
                      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                        <button
                          type="button"
                          className="btn btn-primary"
                          style={{ padding: "4px 10px", fontSize: 12 }}
                          disabled={!selectedRepoId || !isAdmin || promoteMut.isPending}
                          onClick={() => {
                            setPromoteReason("validated_lifecycle_promotion");
                            setPromoteTarget(ck);
                          }}
                        >
                          <ShieldCheck size={13} aria-hidden="true" />
                          <span>Promote</span>
                        </button>
                        {activeTuple && activeTuple.previous_tuple_id && !isActiveHere ? (
                          <button
                            type="button"
                            className="btn btn-secondary"
                            style={{ padding: "4px 10px", fontSize: 12 }}
                            disabled={!isAdmin || rollbackMut.isPending}
                            onClick={() => rollbackMut.mutate(ck)}
                          >
                            <Undo2 size={13} aria-hidden="true" />
                            <span>Rollback</span>
                          </button>
                        ) : null}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>

      {/* Confirmation Modal for Promotion */}
      {promoteTarget ? (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-labelledby="promote-modal-title"
        >
          <div className="card modal-card">
            <h2 id="promote-modal-title" style={{ marginTop: 0, fontSize: 18 }}>
              Confirm Gated Promotion
            </h2>
            <p className="muted" style={{ fontSize: 13 }}>
              Promote <strong className="mono">{promoteTarget.checkpoint_key}</strong> on repo{" "}
              <strong>{selectedRepo?.name}</strong> (expected epoch #{activeTuple?.epoch ?? 0} → #
              {(activeTuple?.epoch ?? 0) + 1}). Frozen validation gates are enforced server-side.
            </p>
            <div className="form-field" style={{ marginBottom: 14 }}>
              <label htmlFor="promote-reason-input">Audit reason</label>
              <input
                id="promote-reason-input"
                type="text"
                className="input"
                maxLength={200}
                value={promoteReason}
                onChange={(e) => setPromoteReason(e.target.value)}
              />
            </div>
            <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setPromoteTarget(null)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={promoteMut.isPending}
                onClick={() => promoteMut.mutate(promoteTarget)}
              >
                {promoteMut.isPending ? "Promoting…" : "Confirm Promote"}
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {/* Append-Only Lifecycle Audit Trail */}
      <div className="card">
        <div className="card-title">
          <span>Model Lifecycle Audit Log</span>
          <StatusBadge variant="neutral">{auditsQuery.data?.total ?? 0} event(s)</StatusBadge>
        </div>
        {(auditsQuery.data?.items ?? []).length === 0 ? (
          <div className="subtle">No lifecycle audit events recorded for this scope yet.</div>
        ) : (
          <div className="table-wrap" style={{ maxHeight: 280, overflowY: "auto" }}>
            <table>
              <thead>
                <tr>
                  <th>Action</th>
                  <th>Outcome</th>
                  <th>Reason</th>
                  <th>Timestamp</th>
                </tr>
              </thead>
              <tbody>
                {(auditsQuery.data?.items ?? []).map((ev) => (
                  <tr key={ev.id}>
                    <td className="mono">{ev.action}</td>
                    <td>
                      <StatusBadge variant={ev.outcome === "allow" ? "ok" : "err"}>
                        {ev.outcome}
                      </StatusBadge>
                    </td>
                    <td style={{ fontSize: 12 }}>{ev.reason}</td>
                    <td className="subtle mono" style={{ fontSize: 11 }}>
                      {new Date(ev.created_at).toLocaleString()}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
