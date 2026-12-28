import type { components } from "./generated/schema";

export type LivenessResponse = components["schemas"]["LivenessResponse"];
export type ReadinessResponse = components["schemas"]["ReadinessResponse"];
export type LoginRequest = components["schemas"]["LoginRequest"];
export type LoginResponse = components["schemas"]["LoginResponse"];
export type UserIdentity = components["schemas"]["UserIdentity"];
export type RepositorySummary = components["schemas"]["RepositorySummary"];
export type RepositoryRegisterRequest = components["schemas"]["RepositoryRegisterRequest"];
export type RepositoryRegisterResponse = components["schemas"]["RepositoryRegisterResponse"];
export type RepositorySyncRequest = components["schemas"]["RepositorySyncRequest"];
export type RepositorySyncResponse = components["schemas"]["RepositorySyncResponse"];
export type RepositoryDetailResponse = components["schemas"]["RepositoryDetailResponse"];
export type SnapshotSummary = components["schemas"]["SnapshotSummary"];
export type PaginatedSnapshots =
  components["schemas"]["PaginatedResponse_SnapshotSummary_"];
export type SymbolStructureItem = components["schemas"]["SymbolStructureItem"];
export type SymbolEvidenceResponse = components["schemas"]["SymbolEvidenceResponse"];
export type StructuralChangeItem = components["schemas"]["StructuralChangeItem"];
export type SnapshotDiffResponse = components["schemas"]["SnapshotDiffResponse"];
export type PaginatedRepositories =
  components["schemas"]["PaginatedResponse_RepositorySummary_"];
export type PaginatedSymbols =
  components["schemas"]["PaginatedResponse_SymbolStructureItem_"];
export type JobResponse = components["schemas"]["JobResponse"];
export type PaginatedJobs = components["schemas"]["PaginatedResponse_JobResponse_"];
export type DiagnosticJobRequest = components["schemas"]["DiagnosticJobRequest"];
export type ErrorEnvelope = components["schemas"]["ErrorEnvelope"];
export type RetrievalModeStatus = components["schemas"]["RetrievalModeStatus"];
export type RetrievalModesResponse = components["schemas"]["RetrievalModesResponse"];
export type RetrievalQueryRequest = components["schemas"]["RetrievalQueryRequest"];
export type RetrievalQueryResponse = components["schemas"]["RetrievalQueryResponse"];
export type RetrievalResultItem = components["schemas"]["RetrievalResultItem"];
export type DynamicMemoryStatusResponse = components["schemas"]["DynamicMemoryStatusResponse"];
export type EvaluationRunSummary = components["schemas"]["EvaluationRunSummary"];
export type EvaluationRunDetail = components["schemas"]["EvaluationRunDetail"];
export type EvaluationCreateRequest = components["schemas"]["EvaluationCreateRequest"];
export type EvaluationEnqueueResponse = components["schemas"]["EvaluationEnqueueResponse"];
export type PaginatedEvaluations =
  components["schemas"]["PaginatedResponse_EvaluationRunSummary_"];
export type ModelCheckpointItem = components["schemas"]["ModelCheckpointItem"];
export type ActiveModelTupleResponse = components["schemas"]["ActiveModelTupleResponse"];
export type ModelsListResponse = components["schemas"]["ModelsListResponse"];
export type PromoteModelRequest = components["schemas"]["PromoteModelRequest"];
export type RollbackModelRequest = components["schemas"]["RollbackModelRequest"];
export type LifecycleActionResponse = components["schemas"]["LifecycleActionResponse"];
export type ModelLifecycleAuditItem = components["schemas"]["ModelLifecycleAuditItem"];
export type PaginatedModelAudits =
  components["schemas"]["PaginatedResponse_ModelLifecycleAuditItem_"];
export type TrainingRunRequest = components["schemas"]["TrainingRunRequest"];
export type ConsolidationRunRequest = components["schemas"]["ConsolidationRunRequest"];

export class ApiError extends Error {
  status: number;
  code: string;
  correlationId?: string;

  constructor(status: number, code: string, message: string, correlationId?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.correlationId = correlationId;
  }
}

let currentCsrfToken: string | null = null;

export function setCsrfToken(token: string | null): void {
  currentCsrfToken = token;
}

export function getCsrfToken(): string | null {
  return currentCsrfToken;
}

async function request<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const method = (options.method ?? "GET").toUpperCase();
  if (currentCsrfToken && ["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
    headers.set("X-STRATUM-CSRF", currentCsrfToken);
  }

  const res = await fetch(path, {
    ...options,
    headers,
    credentials: "same-origin",
  });

  if (!res.ok) {
    let code = `HTTP_${res.status}`;
    let message = res.statusText || "Request failed";
    let correlationId: string | undefined;
    try {
      const payload = (await res.json()) as Partial<ErrorEnvelope>;
      if (payload.error) {
        code = payload.error.code;
        message = payload.error.message;
        correlationId = payload.error.correlation_id;
      }
    } catch {
      // keep fallback error message
    }
    throw new ApiError(res.status, code, message, correlationId);
  }

  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

export async function fetchReadiness(): Promise<ReadinessResponse> {
  const res = await fetch("/health/ready", { credentials: "same-origin" });
  const contentType = res.headers.get("content-type") ?? "";
  if (!contentType.includes("application/json")) {
    throw new ApiError(res.status, "NON_JSON_RESPONSE", "Readiness endpoint unreachable.");
  }
  // Both 200 and 503 return valid ReadinessResponse payloads
  return (await res.json()) as ReadinessResponse;
}

export async function fetchLiveness(): Promise<LivenessResponse> {
  return request<LivenessResponse>("/health/live");
}

export async function login(payload: LoginRequest): Promise<LoginResponse> {
  const data = await request<LoginResponse>("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  setCsrfToken(data.csrf_token);
  return data;
}

export async function logout(): Promise<void> {
  try {
    await request<void>("/api/v1/auth/logout", { method: "POST" });
  } finally {
    setCsrfToken(null);
  }
}

export async function fetchMe(): Promise<UserIdentity> {
  const data = await request<UserIdentity>("/api/v1/auth/me");
  if (data.csrf_token) {
    setCsrfToken(data.csrf_token);
  }
  return data;
}

export async function fetchRepositories(
  limit = 25,
  offset = 0,
): Promise<PaginatedRepositories> {
  return request<PaginatedRepositories>(
    `/api/v1/repositories?limit=${encodeURIComponent(limit)}&offset=${encodeURIComponent(offset)}`,
  );
}

export async function registerRepository(
  payload: RepositoryRegisterRequest,
  idempotencyKey?: string,
): Promise<RepositoryRegisterResponse> {
  const headers: Record<string, string> = {};
  if (idempotencyKey) {
    headers["Idempotency-Key"] = idempotencyKey;
  }
  return request<RepositoryRegisterResponse>("/api/v1/repositories", {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  });
}

export async function fetchRepositoryDetail(repoId: string): Promise<RepositoryDetailResponse> {
  return request<RepositoryDetailResponse>(`/api/v1/repositories/${encodeURIComponent(repoId)}`);
}

export async function syncRepository(
  repoId: string,
  payload: RepositorySyncRequest,
  idempotencyKey?: string,
): Promise<RepositorySyncResponse> {
  const headers: Record<string, string> = {};
  if (idempotencyKey) {
    headers["Idempotency-Key"] = idempotencyKey;
  }
  return request<RepositorySyncResponse>(
    `/api/v1/repositories/${encodeURIComponent(repoId)}/sync`,
    {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
    },
  );
}

export async function fetchSnapshots(
  repoId: string,
  limit = 25,
  offset = 0,
): Promise<PaginatedSnapshots> {
  return request<PaginatedSnapshots>(
    `/api/v1/repositories/${encodeURIComponent(repoId)}/snapshots?limit=${encodeURIComponent(limit)}&offset=${encodeURIComponent(offset)}`,
  );
}

export async function fetchSnapshotStructure(
  repoId: string,
  commitSha: string,
  limit = 100,
  offset = 0,
  opts?: {
    filePath?: string;
    parentSymbolVersionId?: string;
    rootsOnly?: boolean;
  },
): Promise<PaginatedSymbols> {
  const params = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  if (opts?.filePath) params.set("file_path", opts.filePath);
  if (opts?.parentSymbolVersionId) {
    params.set("parent_symbol_version_id", opts.parentSymbolVersionId);
  }
  if (opts?.rootsOnly) params.set("roots_only", "true");
  return request<PaginatedSymbols>(
    `/api/v1/repositories/${encodeURIComponent(repoId)}/snapshots/${encodeURIComponent(commitSha)}/structure?${params.toString()}`,
  );
}

export async function fetchSnapshotDiff(
  repoId: string,
  fromSha: string,
  toSha: string,
  opts?: {
    changeKind?: string;
    includeUnchanged?: boolean;
    limit?: number;
    offset?: number;
  },
): Promise<SnapshotDiffResponse> {
  const params = new URLSearchParams({
    from: fromSha,
    to: toSha,
    limit: String(opts?.limit ?? 100),
    offset: String(opts?.offset ?? 0),
  });
  if (opts?.changeKind) params.set("change_kind", opts.changeKind);
  if (opts?.includeUnchanged) params.set("include_unchanged", "true");
  return request<SnapshotDiffResponse>(
    `/api/v1/repositories/${encodeURIComponent(repoId)}/diff?${params.toString()}`,
  );
}

export async function fetchSymbolEvidence(
  repoId: string,
  commitSha: string,
  symbolVersionId: string,
): Promise<SymbolEvidenceResponse> {
  return request<SymbolEvidenceResponse>(
    `/api/v1/repositories/${encodeURIComponent(repoId)}/snapshots/${encodeURIComponent(commitSha)}/symbols/${encodeURIComponent(symbolVersionId)}`,
  );
}

export async function deleteRepository(
  repoId: string,
  confirmName: string,
): Promise<Record<string, unknown>> {
  return request<Record<string, unknown>>(
    `/api/v1/repositories/${encodeURIComponent(repoId)}?confirm_name=${encodeURIComponent(confirmName)}`,
    { method: "DELETE" },
  );
}

export async function fetchJobs(
  limit = 25,
  offset = 0,
  status?: string,
): Promise<PaginatedJobs> {
  const params = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  if (status) params.set("status", status);
  return request<PaginatedJobs>(`/api/v1/jobs?${params.toString()}`);
}

export async function retryJob(jobId: string): Promise<JobResponse> {
  return request<JobResponse>(`/api/v1/jobs/${encodeURIComponent(jobId)}/retry`, {
    method: "POST",
  });
}

export async function enqueueDiagnosticJob(
  payload: DiagnosticJobRequest,
  idempotencyKey?: string,
): Promise<JobResponse> {
  const headers: Record<string, string> = {};
  if (idempotencyKey) {
    headers["Idempotency-Key"] = idempotencyKey;
  }
  return request<JobResponse>("/api/v1/jobs/diagnostics", {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  });
}

export async function cancelJob(jobId: string): Promise<JobResponse> {
  return request<JobResponse>(`/api/v1/jobs/${encodeURIComponent(jobId)}/cancel`, {
    method: "POST",
  });
}

export async function fetchRetrievalModes(): Promise<RetrievalModesResponse> {
  return request<RetrievalModesResponse>("/api/v1/retrieval/modes");
}

export async function executeRetrievalQuery(
  payload: RetrievalQueryRequest,
  signal?: AbortSignal,
): Promise<RetrievalQueryResponse> {
  return request<RetrievalQueryResponse>("/api/v1/retrieval/query", {
    method: "POST",
    body: JSON.stringify(payload),
    signal,
  });
}

export async function fetchDynamicMemoryStatus(
  repoId: string,
  commitSha: string,
): Promise<DynamicMemoryStatusResponse> {
  return request<DynamicMemoryStatusResponse>(
    `/api/v1/repositories/${encodeURIComponent(repoId)}/snapshots/${encodeURIComponent(commitSha)}/dynamic-memory`,
  );
}

export async function fetchEvaluations(
  limit = 50,
  offset = 0,
  filters?: {
    repositoryId?: string;
    protocolId?: string;
    mode?: string;
    split?: string;
    status?: string;
    seed?: number;
  },
): Promise<PaginatedEvaluations> {
  const params = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  if (filters?.repositoryId) params.set("repository_id", filters.repositoryId);
  if (filters?.protocolId) params.set("protocol_id", filters.protocolId);
  if (filters?.mode) params.set("mode", filters.mode);
  if (filters?.split) params.set("split", filters.split);
  if (filters?.status) params.set("status", filters.status);
  if (filters?.seed !== undefined) params.set("seed", String(filters.seed));
  return request<PaginatedEvaluations>(`/api/v1/evaluations?${params.toString()}`);
}

export async function enqueueEvaluation(
  payload: EvaluationCreateRequest,
  idempotencyKey?: string,
): Promise<EvaluationEnqueueResponse> {
  const headers: Record<string, string> = {};
  if (idempotencyKey) headers["Idempotency-Key"] = idempotencyKey;
  return request<EvaluationEnqueueResponse>("/api/v1/evaluations", {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  });
}

export function getEvaluationExportUrl(runId: string, format: "json" | "csv"): string {
  return `/api/v1/evaluations/${encodeURIComponent(runId)}/export?format=${format}`;
}

export async function fetchEvaluationDetail(runId: string): Promise<EvaluationRunDetail> {
  return request<EvaluationRunDetail>(`/api/v1/evaluations/${encodeURIComponent(runId)}`);
}

export async function fetchModels(repositoryId?: string): Promise<ModelsListResponse> {
  const qs = repositoryId
    ? `?repository_id=${encodeURIComponent(repositoryId)}`
    : "";
  return request<ModelsListResponse>(`/api/v1/models${qs}`);
}

export async function fetchModelAudits(
  repositoryId?: string,
  limit = 50,
): Promise<PaginatedModelAudits> {
  const params = new URLSearchParams({ limit: String(limit) });
  if (repositoryId) params.set("repository_id", repositoryId);
  return request<PaginatedModelAudits>(`/api/v1/models/audits?${params.toString()}`);
}

export async function promoteModel(
  checkpointId: string,
  payload: PromoteModelRequest,
): Promise<LifecycleActionResponse> {
  return request<LifecycleActionResponse>(
    `/api/v1/models/${encodeURIComponent(checkpointId)}/promote`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export async function rollbackModel(
  checkpointId: string,
  payload: RollbackModelRequest,
): Promise<LifecycleActionResponse> {
  return request<LifecycleActionResponse>(
    `/api/v1/models/${encodeURIComponent(checkpointId)}/rollback`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export async function enqueueTrainingRun(
  payload: TrainingRunRequest,
  idempotencyKey?: string,
): Promise<JobResponse> {
  const headers: Record<string, string> = {};
  if (idempotencyKey) headers["Idempotency-Key"] = idempotencyKey;
  return request<JobResponse>("/api/v1/training/runs", {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  });
}

export async function enqueueConsolidation(
  payload: ConsolidationRunRequest,
  idempotencyKey?: string,
): Promise<JobResponse> {
  const headers: Record<string, string> = {};
  if (idempotencyKey) headers["Idempotency-Key"] = idempotencyKey;
  return request<JobResponse>("/api/v1/training/consolidations", {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  });
}
