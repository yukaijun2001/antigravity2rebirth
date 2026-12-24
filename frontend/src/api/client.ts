import type {
  AccountDetail,
  AccountGroup,
  AccountItem,
  AccountListResponse,
  AuthStatus,
  AppealEvent,
  BatchRunsDeltaResponse,
  CheckRun,
  DashboardSummary,
  ProxyEndpoint,
  ResourceStatus,
  ScreenshotItem,
  SystemSettings,
  TakeoverSession,
  TotpPreview,
  TriggerAllTasksResponse,
  TriggerTasksResponse,
} from "../types";

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  if (init?.body !== undefined && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const resp = await fetch(path, {
    credentials: "include",
    ...init,
    headers,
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
    if (resp.status === 401 && !path.startsWith("/api/auth/")) {
      window.dispatchEvent(new CustomEvent("ag:unauthorized"));
    }
    throw new ApiError(detail, resp.status);
  }
  return (await resp.json()) as T;
}

export const api = {
  getAuthStatus: () =>
    request<AuthStatus>("/api/auth/me", { cache: "no-store" }),
  setupAdmin: (payload: {
    username: string;
    password: string;
    remember: boolean;
  }) =>
    request<AuthStatus>("/api/auth/setup", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  loginAdmin: (payload: {
    username: string;
    password: string;
    remember: boolean;
  }) =>
    request<AuthStatus>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  logoutAdmin: () =>
    request<AuthStatus>("/api/auth/logout", { method: "POST" }),
  getHealth: () => request<{ status: string; chrome_detected: boolean; chrome_path: string | null }>("/api/health"),
  getSummary: () => request<DashboardSummary>("/api/dashboard/summary"),
  getSettings: () => request<SystemSettings>("/api/settings"),
  updateSettings: (payload: SystemSettings) =>
    request<SystemSettings>("/api/settings", { method: "PUT", body: JSON.stringify(payload) }),
  getResourceStatus: () =>
    request<ResourceStatus>("/api/resources/status", { cache: "no-store" }),
  reconcileResources: () =>
    request<{ requested: boolean; message: string }>("/api/resources/reconcile", {
      method: "POST",
    }),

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
  getAccountTotp: (id: number) =>
    request<TotpPreview>(`/api/accounts/${id}/totp`, { cache: "no-store" }),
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
    request<TriggerTasksResponse>("/api/tasks/trigger", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  triggerAllTasks: (payload: {
    action: "check" | "check_and_appeal" | "appeal_only" | "login_only";
    force_appeal?: boolean;
    force_browser_login?: boolean;
  }) =>
    request<TriggerAllTasksResponse>("/api/tasks/trigger-all", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  runSchedulerNow: () =>
    request<{ dispatched_count: number; account_ids: number[] }>("/api/tasks/scheduler/run-now", {
      method: "POST",
    }),
  listRuns: (
    options:
      | number
      | {
          limit?: number;
          account_id?: number;
          account_ids?: number[];
          min_id?: number;
          run_type?: string;
          trigger?: string;
          status?: string;
        } = {}
  ) => {
    const opts = typeof options === "number" ? { limit: options } : options;
    const qs = new URLSearchParams();
    if (opts.limit !== undefined) qs.set("limit", String(opts.limit));
    if (opts.account_id !== undefined) qs.set("account_id", String(opts.account_id));
    for (const id of opts.account_ids ?? []) qs.append("account_ids", String(id));
    if (opts.min_id !== undefined) qs.set("min_id", String(opts.min_id));
    if (opts.run_type) qs.set("run_type", opts.run_type);
    if (opts.trigger) qs.set("trigger", opts.trigger);
    if (opts.status) qs.set("status", opts.status);
    return request<CheckRun[]>(`/api/tasks/runs?${qs.toString()}`);
  },
  listBatchRunsDelta: (opts: {
    trigger: string;
    since?: string;
    min_id?: number;
    run_type?: string;
    limit?: number;
  }) => {
    const qs = new URLSearchParams();
    qs.set("trigger", opts.trigger);
    if (opts.since) qs.set("since", opts.since);
    if (opts.min_id !== undefined) qs.set("min_id", String(opts.min_id));
    if (opts.run_type) qs.set("run_type", opts.run_type);
    if (opts.limit !== undefined) qs.set("limit", String(opts.limit));
    return request<BatchRunsDeltaResponse>(
      `/api/tasks/runs/delta?${qs.toString()}`
    );
  },
  listAppeals: (limit = 50) => request<AppealEvent[]>(`/api/tasks/appeals?limit=${limit}`),
  listScreenshots: (limit = 60) => request<ScreenshotItem[]>(`/api/screenshots?limit=${limit}`),

  deleteRun: (id: number) =>
    request<{ deleted: boolean; id: number }>(`/api/tasks/runs/${id}`, { method: "DELETE" }),
  clearRuns: (payload: { account_id?: number | null; keep_latest?: number; include_active?: boolean } = {}) =>
    request<{ deleted: number }>("/api/tasks/runs/clear", { method: "POST", body: JSON.stringify(payload) }),
  deleteAppeal: (id: number) =>
    request<{ deleted: boolean; id: number }>(`/api/tasks/appeals/${id}`, { method: "DELETE" }),
  clearAppeals: (payload: { account_id?: number | null; keep_latest?: number } = {}) =>
    request<{ deleted: number }>("/api/tasks/appeals/clear", { method: "POST", body: JSON.stringify(payload) }),
  deleteScreenshot: (id: number) =>
    request<{ deleted: number; id: number; files_removed: number }>(`/api/screenshots/${id}`, { method: "DELETE" }),
  clearScreenshots: (payload: { account_id?: number | null; keep_latest?: number } = {}) =>
    request<{ deleted: number; files_removed: number }>("/api/screenshots/clear", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listTakeovers: (activeOnly = false) =>
    request<TakeoverSession[]>(`/api/takeovers?active_only=${activeOnly}`),
  resumeTakeover: (id: number) => request<{ resumed: boolean }>(`/api/takeovers/${id}/resume`, { method: "POST" }),
  cancelTakeover: (id: number) => request<{ cancelled: boolean }>(`/api/takeovers/${id}/cancel`, { method: "POST" }),
  deleteTakeover: (id: number) =>
    request<{ deleted: boolean; id: number }>(`/api/takeovers/${id}`, { method: "DELETE" }),
  clearTakeovers: (payload: { account_id?: number | null } = {}) =>
    request<{ deleted: number }>("/api/takeovers/clear", { method: "POST", body: JSON.stringify(payload) }),
};
