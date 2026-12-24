import Badge, { StatusDot } from "./smoothui/badge";
import { APPEALABLE_OFFICIAL_STATE } from "../lib/account-state";

export function OfficialStateBadge({ state }: { state: string }) {
  const styles: Record<
    string,
    { label: string; variant: "success" | "destructive" | "warning" | "secondary" | "outline"; dot?: "online" | "busy" | "away" | "offline"; cls?: string }
  > = {
    ACTIVE: {
      label: "官方: Active",
      variant: "success",
      dot: "online",
      cls: "border-emerald-500/25 bg-emerald-500/12 text-emerald-700 dark:text-emerald-300",
    },
    APPEALABLE_SUSPENDED: {
      label: "官方: Suspended",
      variant: "outline",
      dot: "busy",
      cls: "border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-300",
    },
    FAMILY_MANAGER_RESTRICTED: {
      label: "官方: 家庭组受限",
      variant: "warning",
      dot: "away",
      cls: "border-amber-500/30 bg-amber-500/12 text-amber-800 dark:text-amber-300",
    },
    CHECK_ERROR: {
      label: "官方: 检测异常",
      variant: "warning",
      dot: "busy",
      cls: "border-orange-500/30 bg-orange-500/12 text-orange-700 dark:text-orange-300",
    },
    UNKNOWN: {
      label: "官方: 未检测",
      variant: "secondary",
      dot: "offline",
      cls: "border-border bg-muted/70 text-muted-foreground",
    },
  };
  const item = styles[state] || {
    label: state,
    variant: "secondary" as const,
    dot: "offline" as const,
    cls: "border-border bg-muted text-muted-foreground",
  };
  return (
    <Badge variant={item.variant} className={`h-5.5 gap-1.5 px-2.5 text-[11px] font-medium ${item.cls ?? ""}`}>
      {item.dot && <StatusDot status={item.dot} size="sm" pulse={state === "ACTIVE"} />}
      {item.label}
    </Badge>
  );
}

/**
 * Appeal progress badge. Only rendered for accounts that are confirmed
 * suspended (APPEALABLE_SUSPENDED); an active account never shows "未申诉".
 */
export function AppealStateBadge({
  state,
  officialState,
}: {
  state: string;
  officialState?: string;
}) {
  if (officialState !== undefined && officialState !== APPEALABLE_OFFICIAL_STATE) {
    return null;
  }
  return <AppealStateValueBadge state={state} />;
}

/** Always render an appeal-state value (used by operation result receipts). */
export function AppealStateValueBadge({ state }: { state: string }) {
  const styles: Record<string, { label: string; cls: string }> = {
    NOT_SUBMITTED: {
      label: "未申诉",
      cls: "border-border bg-card text-muted-foreground",
    },
    ACCEPTED_PENDING_REVIEW: {
      label: "已受理·待复核",
      cls: "border-blue-500/30 bg-blue-500/12 text-blue-700 dark:text-blue-300",
    },
    APPROVED_ACKNOWLEDGED: {
      label: "回执已批·待验活",
      cls: "border-indigo-500/30 bg-indigo-500/12 text-indigo-700 dark:text-indigo-300",
    },
    ALREADY_ACTIVE_ACKNOWLEDGED: {
      label: "已是活跃",
      cls: "border-emerald-500/30 bg-emerald-500/12 text-emerald-700 dark:text-emerald-300",
    },
    RESOLVED_ACTIVE: {
      label: "已复活确认",
      cls: "border-teal-500/30 bg-teal-500/12 text-teal-700 dark:text-teal-300",
    },
    SUBMIT_FAILED: {
      label: "申诉失败",
      cls: "border-rose-500/30 bg-rose-500/12 text-rose-700 dark:text-rose-300",
    },
  };
  const item = styles[state] || {
    label: state,
    cls: "border-border bg-muted text-muted-foreground",
  };
  return (
    <Badge variant="outline" className={`h-5.5 px-2.5 text-[11px] font-medium ${item.cls}`}>
      {item.label}
    </Badge>
  );
}

export function TaskStatusBadge({ status }: { status: string }) {
  const styles: Record<
    string,
    { label: string; cls: string; dot: "online" | "busy" | "away" | "offline"; pulse?: boolean }
  > = {
    IDLE: {
      label: "空闲",
      dot: "offline",
      cls: "border-border bg-card text-muted-foreground",
    },
    QUEUED: {
      label: "排队中",
      dot: "away",
      pulse: true,
      cls: "border-sky-500/30 bg-sky-500/12 text-sky-700 dark:text-sky-300",
    },
    RUNNING_HTTP: {
      label: "HTTP 验活中",
      dot: "online",
      pulse: true,
      cls: "border-blue-500/30 bg-blue-500/12 text-blue-700 dark:text-blue-300",
    },
    RUNNING_BROWSER: {
      label: "有头 Chrome 运行中",
      dot: "online",
      pulse: true,
      cls: "border-violet-500/30 bg-violet-500/12 text-violet-700 dark:text-violet-300",
    },
    WAITING_CAPTCHA: {
      label: "等待人工验证 (noVNC)",
      dot: "away",
      pulse: true,
      cls: "border-amber-500/40 bg-amber-500/15 text-amber-800 dark:text-amber-300",
    },
    ERROR: {
      label: "异常",
      dot: "busy",
      cls: "border-rose-500/30 bg-rose-500/12 text-rose-700 dark:text-rose-300",
    },
  };
  const item = styles[status] || {
    label: status,
    dot: "offline" as const,
    cls: "border-border bg-muted text-muted-foreground",
  };
  return (
    <Badge variant="outline" className={`h-5.5 gap-1.5 px-2.5 text-[11px] font-medium ${item.cls}`}>
      <StatusDot status={item.dot} size="sm" pulse={item.pulse} />
      {item.label}
    </Badge>
  );
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  try {
    const d = new Date(value);
    return d.toLocaleString("zh-CN", {
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    });
  } catch {
    return value;
  }
}
