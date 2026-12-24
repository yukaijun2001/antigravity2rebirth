import type { CheckRun } from "../types";

export type OperationAction =
  | "check"
  | "check_and_appeal"
  | "appeal_only"
  | "login_only";

export type OperationItemStatus =
  | "QUEUED"
  | "RUNNING"
  | "WAITING_CAPTCHA"
  | "SUCCEEDED"
  | "FAILED"
  | "TIMEOUT"
  | "SKIPPED";

export type OperationPhase = "running" | "waiting" | "done";

export interface OperationTarget {
  accountId: number;
  email?: string | null;
}

export interface OperationRequest {
  targets: OperationTarget[];
  action: OperationAction;
  forceAppeal?: boolean;
  /** Run the operation across every imported account on the server. */
  scope?: "all";
}

export interface OperationItem {
  accountId: number;
  email: string;
  status: OperationItemStatus;
  baselineRunId: number;
  run: CheckRun | null;
  message: string | null;
  takeoverId: number | null;
}

export interface OperationTask {
  id: string;
  action: OperationAction;
  startedAt: string;
  items: OperationItem[];
  phase: OperationPhase;
  scope?: "all";
}

export const ACTION_META: Record<
  OperationAction,
  { label: string; shortLabel: string; pendingLabel: string }
> = {
  check: {
    label: "立即 HTTP 验活",
    shortLabel: "HTTP 验活",
    pendingLabel: "正在通过 HTTP 协议探测官方状态",
  },
  check_and_appeal: {
    label: "验活并自动申诉",
    shortLabel: "验活 + 申诉",
    pendingLabel: "正在验活，封禁时将自动提交申诉",
  },
  appeal_only: {
    label: "强制提交申诉",
    shortLabel: "强制申诉",
    pendingLabel: "正在强制提交申诉并等待官方回执",
  },
  login_only: {
    label: "有头 Chrome 重登",
    shortLabel: "Chrome 重登",
    pendingLabel: "正在启动有头 Chrome 完成登录与二次验证",
  },
};

export function isTerminalItemStatus(status: OperationItemStatus): boolean {
  return (
    status === "SUCCEEDED" ||
    status === "FAILED" ||
    status === "TIMEOUT" ||
    status === "SKIPPED"
  );
}

export function isActiveItemStatus(status: OperationItemStatus): boolean {
  return (
    status === "QUEUED" ||
    status === "RUNNING" ||
    status === "WAITING_CAPTCHA"
  );
}

export function operationPhase(items: OperationItem[]): OperationPhase {
  if (items.some((item) => isActiveItemStatus(item.status))) {
    return items.some((item) => item.status === "WAITING_CAPTCHA")
      ? "waiting"
      : "running";
  }
  return "done";
}

export function statusFromRun(runStatus: string): OperationItemStatus {
  if (runStatus === "SUCCEEDED") return "SUCCEEDED";
  if (runStatus === "FAILED") return "FAILED";
  if (runStatus === "WAITING_CAPTCHA") return "WAITING_CAPTCHA";
  return "RUNNING";
}

/**
 * The run finished its probe, but the official account is still appealable and
 * no UA1Goc receipt was obtained during this run (e.g. scheduled cooldown).
 * Never present that as "appeal submitted".
 */
export function appealSkipped(run: CheckRun | null): boolean {
  if (!run) return false;
  if (run.status !== "SUCCEEDED") return false;
  if (run.run_type !== "check_and_appeal" && run.run_type !== "appeal_only") {
    return false;
  }
  return (
    run.appeal_submitted === false &&
    run.official_state_after === "APPEALABLE_SUSPENDED"
  );
}

export function appealSkipLabel(run: CheckRun | null): string {
  if (!run || !appealSkipped(run)) return "";
  return run.appeal_skip_reason === "cooldown"
    ? "处于 24 小时申诉冷却期，本次未重复提交 UA1Goc"
    : "本次未取得 UA1Goc 申诉回执";
}
