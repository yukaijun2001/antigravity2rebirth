import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import {
  ACTION_META,
  isTerminalItemStatus,
  operationPhase,
  statusFromRun,
  type OperationItem,
  type OperationRequest,
  type OperationTask,
} from "../lib/operations";
import type { CheckRun } from "../types";

const POLL_INTERVAL_MS = 1500;
const ALL_POLL_INTERVAL_MS = 3000;
const MAX_WATCH_MS = 20 * 60 * 1000;
const ALL_MAX_WATCH_MS = 6 * 60 * 60 * 1000;

interface TaskMeta {
  startedAtMs: number;
  pollFailures: number;
  waitingAlerted: boolean;
  terminalAlerted: boolean;
}

function cloneTask(task: OperationTask): OperationTask {
  return {
    ...task,
    items: task.items.map((item) => ({ ...item })),
  };
}

function isTerminalTask(task: OperationTask): boolean {
  return task.items.every((item) => isTerminalItemStatus(item.status));
}

function runChanged(current: CheckRun | null, next: CheckRun): boolean {
  if (!current) return true;
  return (
    current.id !== next.id ||
    current.status !== next.status ||
    current.engine !== next.engine ||
    current.official_state_after !== next.official_state_after ||
    current.appeal_state_after !== next.appeal_state_after ||
    current.rpc_state_raw !== next.rpc_state_raw ||
    current.rpc_outcome_raw !== next.rpc_outcome_raw ||
    current.rpc_http_status !== next.rpc_http_status ||
    current.egress_ip !== next.egress_ip ||
    current.used_browser_login !== next.used_browser_login ||
    current.captcha_triggered !== next.captcha_triggered ||
    current.error_code !== next.error_code ||
    current.error_message !== next.error_message ||
    current.takeover_id !== next.takeover_id ||
    current.finished_at !== next.finished_at ||
    current.screenshot_ids.length !== next.screenshot_ids.length ||
    (current.log_lines?.length ?? 0) !== (next.log_lines?.length ?? 0)
  );
}

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

/**
 * Tracks dispatched operations until their run reaches a terminal state.
 *
 * The result dialog opens immediately in an executing state, updates live,
 * and can be hidden while polling continues in the background. When a hidden
 * task needs attention (manual CAPTCHA) or finishes, it is surfaced again.
 */
export function useOperationRunner(onChanged?: () => void | Promise<void>) {
  const [operation, setOperation] = useState<OperationTask | null>(null);
  const [hasPending, setHasPending] = useState(false);
  const opsRef = useRef<Map<string, OperationTask>>(new Map());
  const metaRef = useRef<Map<string, TaskMeta>>(new Map());
  const timersRef = useRef<Map<string, number>>(new Map());
  const alertQueueRef = useRef<string[]>([]);
  const visibleIdRef = useRef<string | null>(null);
  const mountedRef = useRef(true);
  const seqRef = useRef(0);
  const onChangedRef = useRef(onChanged);
  onChangedRef.current = onChanged;

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      for (const timer of timersRef.current.values()) {
        window.clearTimeout(timer);
      }
      timersRef.current.clear();
    };
  }, []);

  const notifyChanged = useCallback(() => {
    queueMicrotask(() => {
      try {
        void onChangedRef.current?.();
      } catch {
        // Refresh failures must not break operation tracking.
      }
    });
  }, []);

  const syncPending = useCallback(() => {
    const pending = Array.from(opsRef.current.values()).some(
      (task) => task.phase !== "done"
    );
    setHasPending((prev) => (prev === pending ? prev : pending));
  }, []);

  const presentNext = useCallback(() => {
    if (!mountedRef.current || visibleIdRef.current) return;
    while (alertQueueRef.current.length > 0) {
      const nextId = alertQueueRef.current.shift();
      if (!nextId) return;
      const task = opsRef.current.get(nextId);
      if (!task) continue;
      visibleIdRef.current = nextId;
      setOperation(cloneTask(task));
      const meta = metaRef.current.get(nextId);
      if (meta && task.phase === "waiting") meta.waitingAlerted = true;
      if (meta && task.phase === "done") meta.terminalAlerted = true;
      return;
    }
  }, []);

  const queueAlert = useCallback(
    (taskId: string) => {
      if (!alertQueueRef.current.includes(taskId)) {
        alertQueueRef.current.push(taskId);
      }
      presentNext();
    },
    [presentNext]
  );

  const publishTask = useCallback(
    (task: OperationTask, forceVisible = false) => {
      opsRef.current.set(task.id, task);
      syncPending();
      const meta = metaRef.current.get(task.id);
      const isVisible = visibleIdRef.current === task.id;

      if (isVisible) {
        if (mountedRef.current) setOperation(cloneTask(task));
        if (meta && task.phase === "waiting") meta.waitingAlerted = true;
        if (meta && task.phase === "done") meta.terminalAlerted = true;
        return;
      }

      if (forceVisible) {
        queueAlert(task.id);
        return;
      }

      if (meta && task.phase === "waiting" && !meta.waitingAlerted) {
        meta.waitingAlerted = true;
        queueAlert(task.id);
        return;
      }
      if (meta && task.phase === "done" && !meta.terminalAlerted) {
        meta.terminalAlerted = true;
        queueAlert(task.id);
      }
    },
    [queueAlert, syncPending]
  );

  const closeOperation = useCallback(() => {
    const operationId = visibleIdRef.current;
    if (!operationId) return;
    visibleIdRef.current = null;
    setOperation(null);
    const task = opsRef.current.get(operationId);
    if (task && isTerminalTask(task)) {
      opsRef.current.delete(operationId);
      metaRef.current.delete(operationId);
    }
    syncPending();
    window.setTimeout(presentNext, 0);
  }, [presentNext, syncPending]);

  const runOperation = useCallback(
    async (request: OperationRequest) => {
      const isAllScope = request.scope === "all";
      const seen = new Set<number>();
      const targets = isAllScope
        ? []
        : request.targets.filter((target) => {
            if (seen.has(target.accountId)) return false;
            seen.add(target.accountId);
            return true;
          });
      if (!isAllScope && targets.length === 0) return;

      const id = `op-${Date.now()}-${++seqRef.current}`;
      const action = request.action;
      const trigger = targets.length === 1 ? "manual" : "batch";
      const startedAt = new Date().toISOString();
      const optimisticItems: OperationItem[] = isAllScope
        ? [
            {
              accountId: -1,
              email: "全部已导入账号",
              status: "QUEUED",
              baselineRunId: 0,
              run: null,
              message: `正在派发全部账号 · ${ACTION_META[action].label}`,
              takeoverId: null,
            },
          ]
        : targets.map((target) => ({
            accountId: target.accountId,
            email: target.email || `账号 #${target.accountId}`,
            status: "QUEUED",
            baselineRunId: 0,
            run: null,
            message: `正在派发 · ${ACTION_META[action].label}`,
            takeoverId: null,
          }));
      const optimisticTask: OperationTask = {
        id,
        action,
        startedAt,
        items: optimisticItems,
        phase: "running",
        scope: isAllScope ? "all" : undefined,
      };

      metaRef.current.set(id, {
        startedAtMs: Date.now(),
        pollFailures: 0,
        waitingAlerted: false,
        terminalAlerted: false,
      });
      publishTask(optimisticTask, true);

      let items: OperationItem[] = [];
      let batchTrigger = "";
      let batchSince = "";
      let allBaselineRunId = 0;
      try {
        if (isAllScope) {
          const response = await api.triggerAllTasks({
            action,
            force_appeal: request.forceAppeal,
          });
          batchTrigger = response.batch_trigger;
          batchSince = response.server_time;
          allBaselineRunId = response.baseline_run_id;
          const queuedSet = new Set(response.queued_account_ids);
          items = response.accounts.map((account) => {
            const queued = queuedSet.has(account.id);
            return {
              accountId: account.id,
              email: account.email,
              status: queued ? "QUEUED" : "SKIPPED",
              baselineRunId: response.baseline_run_id,
              run: null,
              message: queued
                ? `已入队 · ${ACTION_META[action].label}`
                : response.skipped_reasons[String(account.id)] ||
                  "当前未能入队，本次未派发任务",
              takeoverId: null,
            };
          });
        } else {
          const response = await api.triggerTasks({
            account_ids: targets.map((target) => target.accountId),
            action,
            force_appeal: request.forceAppeal,
          });
          const queuedSet = new Set(response.queued_account_ids);
          items = targets.map((target) => {
            const queued = queuedSet.has(target.accountId);
            return {
              accountId: target.accountId,
              email: target.email || `账号 #${target.accountId}`,
              status: queued ? "QUEUED" : "SKIPPED",
              baselineRunId: response.baseline_run_ids[String(target.accountId)] ?? 0,
              run: null,
              message: queued
                ? `已入队 · ${ACTION_META[action].label}`
                : response.skipped_reasons[String(target.accountId)] ||
                  "当前未能入队，本次未派发任务",
              takeoverId: null,
            };
          });
        }
      } catch (err) {
        if (!mountedRef.current) return;
        const message = `任务派发失败：${errorText(err)}`;
        const failedItems: OperationItem[] = optimisticItems.map((item) => ({
          ...item,
          status: "FAILED",
          message,
        }));
        publishTask({
          ...optimisticTask,
          items: failedItems,
          phase: "done",
        });
        return;
      }
      if (!mountedRef.current) return;

      const dispatchedTask: OperationTask = {
        ...optimisticTask,
        items,
        phase: operationPhase(items),
      };
      publishTask(dispatchedTask);
      notifyChanged();

      if (!items.some((item) => item.status === "QUEUED")) return;

      const markTimedOut = (message: string) => {
        const current = opsRef.current.get(id);
        if (!current) return;
        const nextItems = current.items.map((item) =>
          isTerminalItemStatus(item.status)
            ? item
            : { ...item, status: "TIMEOUT" as const, message }
        );
        publishTask({
          ...current,
          items: nextItems,
          phase: "done",
        });
        notifyChanged();
      };

      const schedulePoll = (delay: number) => {
        if (!mountedRef.current) return;
        const timer = window.setTimeout(() => {
          timersRef.current.delete(id);
          void poll();
        }, delay);
        timersRef.current.set(id, timer);
      };

      const poll = async () => {
        if (!mountedRef.current) return;
        const task = opsRef.current.get(id);
        const meta = metaRef.current.get(id);
        if (!task || !meta || task.phase === "done") return;

        const maxWatchMs = isAllScope ? ALL_MAX_WATCH_MS : MAX_WATCH_MS;
        if (Date.now() - meta.startedAtMs > maxWatchMs) {
          markTimedOut("等待执行结果超时，请稍后在日志留证中查看");
          return;
        }

        const pending = task.items.filter(
          (item) => !isTerminalItemStatus(item.status)
        );
        if (pending.length === 0) return;

        try {
          let runs: CheckRun[] = [];
          if (isAllScope) {
            let cursor = allBaselineRunId;
            let nextSince = batchSince;
            let drained = false;
            for (let page = 0; page < 100; page += 1) {
              const delta = await api.listBatchRunsDelta({
                trigger: batchTrigger,
                since: batchSince,
                min_id: cursor,
                run_type: action,
                limit: 500,
              });
              if (page === 0) nextSince = delta.server_time;
              runs.push(...delta.runs);
              if (!delta.has_more || delta.runs.length === 0) {
                drained = true;
                break;
              }
              cursor = delta.runs[delta.runs.length - 1].id;
            }
            // Only advance the cursor once the full delta was drained.
            if (drained) batchSince = nextSince;
          } else {
            const minBaseline = Math.min(
              ...pending.map((item) => item.baselineRunId)
            );
            const accountIds = Array.from(
              new Set(pending.map((item) => item.accountId))
            );
            runs = await api.listRuns({
              account_ids: accountIds,
              min_id: minBaseline,
              run_type: action,
              trigger,
              limit: Math.min(500, Math.max(100, accountIds.length * 12)),
            });
          }
          meta.pollFailures = 0;

          const activeTrigger = isAllScope ? batchTrigger : trigger;
          const bestByAccount = new Map<number, CheckRun>();
          for (const run of runs) {
            if (run.run_type !== action || run.trigger !== activeTrigger) continue;
            const current = bestByAccount.get(run.account_id);
            if (!current || run.id > current.id) {
              bestByAccount.set(run.account_id, run);
            }
          }

          let changed = false;
          const nextItems = task.items.map((item) => {
            if (isTerminalItemStatus(item.status)) return item;
            const run = bestByAccount.get(item.accountId);
            if (!run || run.id <= item.baselineRunId) return item;

            const nextStatus = statusFromRun(run.status);
            let message: string | null = null;
            if (nextStatus === "QUEUED") {
              message = `已入队 · ${ACTION_META[action].label}`;
            } else if (nextStatus === "RUNNING") {
              message = run.used_browser_login
                ? "有头 Chrome 正在执行登录与确认"
                : "任务正在执行";
            } else if (nextStatus === "WAITING_CAPTCHA") {
              message = "检测到人机验证，等待人工接管完成";
            } else if (nextStatus === "FAILED") {
              const code = run.error_code ? `${run.error_code}` : "";
              const detail = run.error_message || "";
              message = code && detail ? `${code}：${detail}` : code || detail || "任务执行失败";
            } else {
              message = run.captcha_triggered
                ? "已通过人工验证并完成操作"
                : "任务执行完成";
            }

            const takeoverId =
              run.takeover_id ??
              (nextStatus === "WAITING_CAPTCHA" ? item.takeoverId : null);
            const email =
              item.email.startsWith("账号 #") && run.account_email
                ? run.account_email
                : item.email;

            if (
              !runChanged(item.run, run) &&
              item.status === nextStatus &&
              item.message === message &&
              item.takeoverId === takeoverId &&
              item.email === email
            ) {
              return item;
            }
            changed = true;
            return {
              ...item,
              email,
              run,
              status: nextStatus,
              message,
              takeoverId,
            };
          });

          if (changed) {
            publishTask({
              ...task,
              items: nextItems,
              phase: operationPhase(nextItems),
            });
            notifyChanged();
          }

          const latest = opsRef.current.get(id);
          if (latest && latest.phase !== "done") {
            schedulePoll(isAllScope ? ALL_POLL_INTERVAL_MS : POLL_INTERVAL_MS);
          }
        } catch {
          meta.pollFailures += 1;
          if (Date.now() - meta.startedAtMs > maxWatchMs) {
            markTimedOut("执行结果同步超时，请稍后在日志留证中查看");
            return;
          }
          schedulePoll(
            Math.min(
              5000,
              (isAllScope ? ALL_POLL_INTERVAL_MS : POLL_INTERVAL_MS) *
                Math.min(3, meta.pollFailures)
            )
          );
        }
      };

      schedulePoll(300);
    },
    [notifyChanged, publishTask]
  );

  return { operation, runOperation, closeOperation, hasPending };
}
