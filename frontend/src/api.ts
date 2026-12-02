export type GateOutcome = "PASS" | "FAIL" | "NOT_REACHED";
export type Disposition =
  | "COMMITTED"
  | "AWAITING_HUMAN_REVIEW"
  | "REFUSED";

export interface GateResult {
  gate: string;
  outcome: GateOutcome;
  reason: string;
  observed?: number | null;
  threshold?: number | null;
}

export interface Citation {
  rule_id: string;
  rule_version: string;
  provision: string;
}

export interface Determination {
  question: string;
  answer: string;
  citations: Citation[];
  computed_values: Record<string, string | number>;
  confidence: number;
  affects_net_pay: boolean;
  affects_statutory_filing: boolean;
  affects_worker_classification: boolean;
}

export interface CaseFile {
  case_id: string;
  input_hash: string;
  rule_version: string;
  rule_versions_consulted: string[];
  anomaly_type: string | null;
  terminate_reason: string | null;
  gate_results: GateResult[];
  determinations: Determination[];
  confidence_threshold: number;
  disposition: Disposition;
  audit_entry_id: number;
  created_at: string;
}

export interface CaseInput {
  anomaly_description: string;
  worker_classification: string;
  jurisdiction: string;
  period: { year: number; month?: number | null };
  gross_amount: string;
  rule_version: string;
  metadata: Record<string, string>;
}

export interface ScenarioSummary {
  number: number;
  name: string;
  description: string;
  expected_disposition: Disposition;
  expected_gate: string;
  requires_stub: boolean;
  destructive: boolean;
}

export interface AuditVerify {
  intact: boolean;
  broken_entry_id: number | null;
  entries: number;
}

export interface AuditEntry {
  id: number;
  case_id: string;
  timestamp: string;
  input_hash: string;
  disposition: Disposition;
  confidence: number | null;
  threshold: number | null;
  reviewer_id: string | null;
  reviewer_decision: string | null;
  prev_hash: string;
  entry_hash: string;
}

const API_BASE =
  (import.meta as unknown as { env?: Record<string, string> }).env
    ?.VITE_API_BASE ?? "http://localhost:8000";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") {
        detail = body.detail;
      }
    } catch {
      // keep the status line
    }
    throw new ApiError(response.status, detail);
  }
  return (await response.json()) as T;
}

export function submitCase(input: CaseInput): Promise<CaseFile> {
  return request<CaseFile>("/cases", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function getCase(caseId: string): Promise<CaseFile> {
  return request<CaseFile>(`/cases/${caseId}`);
}

export function reviewCase(
  caseId: string,
  reviewerId: string,
  decision: "APPROVE" | "REJECT",
  rationale: string,
): Promise<CaseFile> {
  return request<CaseFile>(`/cases/${caseId}/review`, {
    method: "POST",
    body: JSON.stringify({
      reviewer_id: reviewerId,
      decision,
      rationale,
    }),
  });
}

export function verifyAudit(): Promise<AuditVerify> {
  return request<AuditVerify>("/audit/verify");
}

export function getAuditEntries(
  limit = 50,
  offset = 0,
): Promise<{ entries: AuditEntry[]; count: number }> {
  return request<{ entries: AuditEntry[]; count: number }>(
    `/audit/entries?limit=${limit}&offset=${offset}`,
  );
}

export function getScenarios(): Promise<ScenarioSummary[]> {
  return request<ScenarioSummary[]>("/scenarios");
}

export function runScenario(number: number): Promise<CaseFile> {
  return request<CaseFile>(`/scenarios/${number}/run`, { method: "POST" });
}
