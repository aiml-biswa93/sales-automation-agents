/**
 * API client — wraps fetch calls to the FastAPI backend.
 * Automatically attaches the Firebase ID token as Bearer auth.
 */
import { auth } from "@/lib/firebase";

const BASE = process.env.NEXT_PUBLIC_API_URL || "";

async function getToken(): Promise<string | null> {
  const user = auth.currentUser;
  if (!user) return null;
  return user.getIdToken();
}

async function apiFetch<T>(path: string, opts: RequestInit = {}): Promise<T> {
  const token = await getToken();
  const res = await fetch(`${BASE}${path}`, {
    ...opts,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...opts.headers,
    },
  });
  if (!res.ok) {
    const err = await res.text();
    throw new Error(`API ${res.status}: ${err}`);
  }
  return res.json() as Promise<T>;
}

// ── Lead endpoints ──────────────────────────────────────────────────────
export const api = {
  health: () => apiFetch<{ status: string; llm_backend: string; model: string; cost: string }>("/health"),

  // Trigger a new pipeline run
  triggerRun: (icp: object) =>
    apiFetch<{ run_id: string; status: string }>("/leads/run", {
      method: "POST",
      body: JSON.stringify(icp),
    }),

  // List leads (with optional filters)
  listLeads: (params?: { run_id?: string; status?: string; min_score?: number }) => {
    const qs = params ? "?" + new URLSearchParams(params as Record<string, string>).toString() : "";
    return apiFetch<Lead[]>(`/leads${qs}`);
  },

  // LinkedIn DM queue
  listDmQueue: (status = "pending_approval") =>
    apiFetch<DmQueueItem[]>(`/linkedin-queue?status=${status}`),

  approveDm: (id: string, edited_text?: string) =>
    apiFetch<DmQueueItem>(`/linkedin-queue/${id}/approve`, {
      method: "POST",
      body: JSON.stringify({ edited_text }),
    }),

  rejectDm: (id: string, reason?: string) =>
    apiFetch<DmQueueItem>(`/linkedin-queue/${id}/reject`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
};

// ── Types (mirror FastAPI schemas) ──────────────────────────────────────
export interface Lead {
  id:            string;
  first_name?:   string;
  last_name?:    string;
  email:         string;
  linkedin_url?: string;
  company?:      string;
  job_title?:    string;
  industry?:     string;
  company_size?: number;
  score?:        number;
  status:        string;
}

export interface DmQueueItem {
  id:          string;
  lead_id:     string;
  dm_text:     string;
  status:      string;
  created_at:  string;
  lead?:       Lead;
}

export interface SSEEvent {
  type:      string;
  node?:     string;
  message?:  string;
  lead?:     Lead;
  timestamp: string;
}
