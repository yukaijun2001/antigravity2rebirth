import type {
  AccountDetail,
  AccountGroup,
  AccountItem,
  AccountListResponse,
  AppealEvent,
  CheckRun,
  DashboardSummary,
  ProxyEndpoint,
  ScreenshotItem,
  SystemSettings,
  TakeoverSession,
  TotpPreview,
} from "../types";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(path, {
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    ...init,
  });
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const body = await resp.json();
      detail = body.detail || JSON.stringify(body);
    } catch {
      const text = await resp.text();
      if (text) detail = text.slice(0, 200);
    }
    throw new Error(detail);
  }
  return (await resp.json()) as T;
}

export const api = {
  getHealth: () => request<{ status: string; chrome_detected: boolean; chrome_path: string | null }>("/api/health"),
  getSummary: () => request<DashboardSummary>("/api/dashboard/summary"),
  getSettings: () => request<SystemSettings>("/api/settings"),
  updateSettings: (payload: SystemSettings) =>
    request<SystemSettings>("/api/settings", { method: "PUT", body: JSON.stringify(payload) }),

  listAccounts: (params: Record<string, string | number | boolean | undefined>) => {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) {
      if (v !== undefined && v !== "" && v !== null) qs.set(k, String(v));
    }
    return request<AccountListResponse>(`/api/accounts?${qs.toString()}`);
  },
  createAccount: (payload: Record<string, unknown>) =>
    request<AccountItem>("/api/accounts", { method: "POST", body: JSON.stringify(payload) }),
  updateAccount: (id: number, payload: Record<string, unknown>) =>
    request<AccountItem>(`/api/accounts/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteAccount: (id: number) =>
    request<{ deleted: boolean }>(`/api/accounts/${id}`, { method: "DELETE" }),
  getAccountDetail: (id: number) => request<AccountDetail>(`/api/accounts/${id}`),
  getAccountTotp: (id: number) => request<TotpPreview>(`/api/accounts/${id}/totp`),
  previewTotp: (secret: string) =>
    request<TotpPreview>("/api/accounts/totp-preview", { method: "POST", body: JSON.stringify({ secret }) }),
  batchImportAccounts: (payload: {
    raw_text: string;
    delimiter: string;
    group_id: number | null;
    auto_assign_proxy: boolean;
    overwrite_existing: boolean;
    recheck_interval_hours: number | null;
  }) =>
    request<{ total_lines: number; created: number; updated: number; skipped: number; errors: Array<Record<string, unknown>> }>(
      "/api/accounts/batch-import",
      { method: "POST", body: JSON.stringify(payload) }
    ),

  listGroups: () => request<AccountGroup[]>("/api/groups"),
  createGroup: (payload: Record<string, unknown>) =>
    request<AccountGroup>("/api/groups", { method: "POST", body: JSON.stringify(payload) }),
  deleteGroup: (id: number) => request<{ deleted: boolean }>(`/api/groups/${id}`, { method: "DELETE" }),

  listProxies: () => request<ProxyEndpoint[]>("/api/proxies"),
  createProxy: (payload: Record<string, unknown>) =>
    request<ProxyEndpoint>("/api/proxies", { method: "POST", body: JSON.stringify(payload) }),
  bulkImportProxies: (payload: { raw_text: string; default_region?: string; default_max_accounts: number }) =>
    request<{ created: number; errors: Array<Record<string, unknown>> }>("/api/proxies/bulk-import", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  probeProxy: (id: number) => request<ProxyEndpoint>(`/api/proxies/${id}/probe`, { method: "POST" }),
  autoAssignProxies: () =>
    request<{ assigned: number; remaining_unassigned: number }>("/api/proxies/auto-assign", { method: "POST" }),
  deleteProxy: (id: number) => request<{ deleted: boolean }>(`/api/proxies/${id}`, { method: "DELETE" }),

  triggerTasks: (payload: {
    account_ids: number[];
    action: "check" | "check_and_appeal" | "appeal_only" | "login_only";
    force_appeal?: boolean;
    force_browser_login?: boolean;
  }) =>
    request<{ queued_count: number; queued_account_ids: number[] }>("/api/tasks/trigger", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  runSchedulerNow: () =>
    request<{ dispatched_count: number; account_ids: number[] }>("/api/tasks/scheduler/run-now", {
      method: "POST",
    }),
  listRuns: (limit = 50) => request<CheckRun[]>(`/api/tasks/runs?limit=${limit}`),
  listAppeals: (limit = 50) => request<AppealEvent[]>(`/api/tasks/appeals?limit=${limit}`),
  listScreenshots: (limit = 60) => request<ScreenshotItem[]>(`/api/screenshots?limit=${limit}`),

  listTakeovers: (activeOnly = false) =>
    request<TakeoverSession[]>(`/api/takeovers?active_only=${activeOnly}`),
  resumeTakeover: (id: number) => request<{ resumed: boolean }>(`/api/takeovers/${id}/resume`, { method: "POST" }),
  cancelTakeover: (id: number) => request<{ cancelled: boolean }>(`/api/takeovers/${id}/cancel`, { method: "POST" }),
};
