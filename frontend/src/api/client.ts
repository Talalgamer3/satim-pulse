import type {
  AskRequest,
  AskResponse,
  AuditLogResponse,
  DataSplit,
  ForecastListResponse,
  HealthResponse,
  HealthStatus,
  MerchantDetailResponse,
  MerchantListResponse,
  ModelComparisonResponse,
  OverviewResponse,
  PlaybooksResponse,
  ProblemDetail,
  RunSummaryResponse,
  ThresholdSimulationResponse,
  TriageBand,
  TriageItem,
  TriageQueueResponse,
  TriageStatus,
  TriageUpdatePayload,
} from "./types";

export class ApiError extends Error {
  status: number;
  title: string;
  requestId?: string;

  constructor(problem: ProblemDetail) {
    super(problem.detail || problem.title || `HTTP ${problem.status}`);
    this.name = "ApiError";
    this.status = problem.status;
    this.title = problem.title;
    this.requestId = problem.request_id;
  }
}

function buildQuery(params: Record<string, string | number | undefined | null>): string {
  const qs = new URLSearchParams();
  for (const [key, val] of Object.entries(params)) {
    if (val !== undefined && val !== null && String(val).trim() !== "") {
      qs.set(key, String(val));
    }
  }
  const encoded = qs.toString();
  return encoded ? `?${encoded}` : "";
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    headers: {
      Accept: "application/json",
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
      ...init?.headers,
    },
    ...init,
  });

  if (!response.ok) {
    let problem: ProblemDetail = {
      type: "about:blank",
      title: response.statusText || "Request failed",
      status: response.status,
      detail: `Request failed with status ${response.status}`,
    };
    try {
      const parsed = (await response.json()) as Partial<ProblemDetail>;
      problem = {
        type: parsed.type ?? "about:blank",
        title: parsed.title ?? problem.title,
        status: parsed.status ?? response.status,
        detail: parsed.detail ?? problem.detail,
        instance: parsed.instance,
        request_id: parsed.request_id,
      };
    } catch {
      // Fallback to status-based problem detail when body is non-JSON.
    }
    throw new ApiError(problem);
  }

  return (await response.json()) as T;
}

export function fetchHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/api/health");
}

export function fetchOverview(): Promise<OverviewResponse> {
  return requestJson<OverviewResponse>("/api/overview");
}

export function fetchModelComparison(): Promise<ModelComparisonResponse> {
  return requestJson<ModelComparisonResponse>("/api/model-comparison");
}

export function fetchRunSummary(): Promise<RunSummaryResponse> {
  return requestJson<RunSummaryResponse>("/api/run-summary");
}

export function fetchMerchants(filters?: {
  status?: HealthStatus;
  category?: string;
  search?: string;
}): Promise<MerchantListResponse> {
  const qs = buildQuery({
    status: filters?.status,
    category: filters?.category,
    search: filters?.search,
  });
  return requestJson<MerchantListResponse>(`/api/merchants${qs}`);
}

export function fetchMerchantDetail(merchantId: string): Promise<MerchantDetailResponse> {
  return requestJson<MerchantDetailResponse>(
    `/api/merchants/${encodeURIComponent(merchantId)}`
  );
}

export function fetchForecasts(merchantId?: string): Promise<ForecastListResponse> {
  const qs = buildQuery({ merchant_id: merchantId });
  return requestJson<ForecastListResponse>(`/api/forecasts${qs}`);
}

export function fetchTriageQueue(filters?: {
  priority_band?: TriageBand;
  status?: TriageStatus;
  anomaly_type?: string;
  split?: DataSplit;
}): Promise<TriageQueueResponse> {
  const qs = buildQuery({
    priority_band: filters?.priority_band,
    status: filters?.status,
    anomaly_type: filters?.anomaly_type,
    split: filters?.split,
  });
  return requestJson<TriageQueueResponse>(`/api/triage${qs}`);
}

export function patchTriageItem(
  triageId: string,
  payload: TriageUpdatePayload
): Promise<TriageItem> {
  return requestJson<TriageItem>(`/api/triage/${encodeURIComponent(triageId)}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function fetchAuditLog(params?: {
  triage_id?: string;
  limit?: number;
}): Promise<AuditLogResponse> {
  const qs = buildQuery({
    triage_id: params?.triage_id,
    limit: params?.limit,
  });
  return requestJson<AuditLogResponse>(`/api/audit-log${qs}`);
}

export function fetchPlaybooks(): Promise<PlaybooksResponse> {
  return requestJson<PlaybooksResponse>("/api/playbooks");
}

export function fetchThresholdSimulation(
  threshold: number
): Promise<ThresholdSimulationResponse> {
  const qs = buildQuery({ threshold: threshold.toFixed(2) });
  return requestJson<ThresholdSimulationResponse>(`/api/simulator/threshold${qs}`);
}

export function askSatim(question: string): Promise<AskResponse> {
  const payload: AskRequest = { question };
  return requestJson<AskResponse>("/api/ask", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getTriageExportUrl(): string {
  return "/api/exports/triage";
}

export function getYpredExportUrl(): string {
  return "/api/exports/ypred";
}

export async function downloadCsv(url: string, filename: string): Promise<void> {
  const response = await fetch(url);
  if (!response.ok) {
    throw new ApiError({
      type: "about:blank",
      title: "Export failed",
      status: response.status,
      detail: `Could not download ${filename} (HTTP ${response.status})`,
    });
  }
  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(objectUrl);
}
