import { type ReactNode, useEffect, useMemo, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import {
  AlertTriangle,
  Ban,
  Camera,
  CheckCircle2,
  ChevronDown,
  Clock3,
  Cpu,
  Globe2,
  LoaderCircle,
  MonitorPlay,
  XCircle,
} from "lucide-react";
import {
  ACTION_META,
  appealSkipped,
  appealSkipLabel,
  isTerminalItemStatus,
  type OperationItem,
  type OperationItemStatus,
  type OperationTask,
} from "../lib/operations";
import type { CheckRun } from "../types";
import {
  AppealStateValueBadge,
  OfficialStateBadge,
  formatDateTime,
} from "./StatusBadge";
import Badge from "./smoothui/badge";
import Dialog from "./smoothui/dialog";
import SmoothButton from "./smoothui/smooth-button";
import { Lightbox } from "./interior/lightbox";

interface Props {
  operation: OperationTask | null;
  onClose: () => void;
  onOpenAccount?: (accountId: number) => void;
  onOpenTakeover?: (item: OperationItem) => void;
}

type Tone =
  | "running"
  | "waiting"
  | "success"
  | "partial"
  | "warning"
  | "failure"
  | "skipped";

const STATUS_LABEL: Record<OperationItemStatus, string> = {
  QUEUED: "排队中",
  RUNNING: "执行中",
  WAITING_CAPTCHA: "等待人工验证",
  SUCCEEDED: "成功",
  FAILED: "失败",
  TIMEOUT: "超时",
  SKIPPED: "未派发",
};

const MAX_COLLAPSED_ITEMS = 60;

function itemPriority(item: OperationItem): number {
  if (item.status === "WAITING_CAPTCHA") return 0;
  if (item.status === "FAILED" || item.status === "TIMEOUT") return 1;
  if (appealSkipped(item.run)) return 2;
  if (item.status === "RUNNING") return 3;
  if (item.status === "QUEUED") return 4;
  if (item.status === "SKIPPED") return 5;
  return 6;
}

const OFFICIAL_LABEL: Record<string, string> = {
  ACTIVE: "Active",
  APPEALABLE_SUSPENDED: "Suspended",
  FAMILY_MANAGER_RESTRICTED: "家庭组受限",
  CHECK_ERROR: "检测异常",
  UNKNOWN: "未检测",
};

function operationTone(operation: OperationTask): Tone {
  const counts = countStatuses(operation.items);
  const active = counts.QUEUED + counts.RUNNING + counts.WAITING_CAPTCHA;
  const failed = counts.FAILED + counts.TIMEOUT;
  if (active > 0) return counts.WAITING_CAPTCHA > 0 ? "waiting" : "running";
  if (failed > 0) return counts.SUCCEEDED > 0 ? "partial" : "failure";
  if (counts.SUCCEEDED > 0) {
    if (operation.items.some((item) => appealSkipped(item.run))) return "warning";
    return counts.SKIPPED > 0 ? "partial" : "success";
  }
  if (counts.SKIPPED > 0) return "skipped";
  return "running";
}

function countStatuses(items: OperationItem[]): Record<OperationItemStatus, number> {
  const counts: Record<OperationItemStatus, number> = {
    QUEUED: 0,
    RUNNING: 0,
    WAITING_CAPTCHA: 0,
    SUCCEEDED: 0,
    FAILED: 0,
    TIMEOUT: 0,
    SKIPPED: 0,
  };
  for (const item of items) counts[item.status] += 1;
  return counts;
}

function itemTone(item: OperationItem): Tone {
  if (appealSkipped(item.run)) return "warning";
  if (item.status === "SUCCEEDED") return "success";
  if (item.status === "FAILED" || item.status === "TIMEOUT") return "failure";
  if (item.status === "WAITING_CAPTCHA") return "waiting";
  if (item.status === "SKIPPED") return "skipped";
  return "running";
}

function StatusGlyph({
  status,
  className = "size-4",
}: {
  status: OperationItemStatus;
  className?: string;
}) {
  if (status === "SUCCEEDED") return <CheckCircle2 className={className} />;
  if (status === "FAILED") return <XCircle className={className} />;
  if (status === "TIMEOUT") return <Clock3 className={className} />;
  if (status === "WAITING_CAPTCHA") return <MonitorPlay className={className} />;
  if (status === "SKIPPED") return <Ban className={className} />;
  if (status === "RUNNING") return <LoaderCircle className={`${className} animate-spin`} />;
  return <Clock3 className={className} />;
}

function engineLabel(engine: string | null | undefined): string {
  if (!engine) return "—";
  if (engine === "http") return "HTTP 协议";
  if (engine === "browser_hybrid") return "有头 Chrome 辅助";
  if (engine === "novnc_manual") return "noVNC 人工接管";
  return engine;
}

function durationLabel(run: CheckRun | null, status: OperationItemStatus): string {
  if (!run) {
    if (status === "QUEUED") return "等待中";
    if (status === "SUCCEEDED" || status === "SKIPPED") return "—";
    return "进行中";
  }
  if (!run.finished_at) {
    return isTerminalItemStatus(status) ? "—" : "进行中";
  }
  const start = new Date(run.started_at).getTime();
  const end = new Date(run.finished_at).getTime();
  if (!Number.isFinite(start) || !Number.isFinite(end) || end < start) return "—";
  const ms = end - start;
  if (ms < 1000) return "<1 秒";
  const seconds = Math.round(ms / 1000);
  if (seconds < 60) return `${seconds} 秒`;
  return `${Math.floor(seconds / 60)} 分 ${seconds % 60} 秒`;
}

function rowSummary(item: OperationItem): string {
  const run = item.run;
  if (run?.error_message) {
    return [run.error_code, run.error_message].filter(Boolean).join(" · ");
  }
  if (appealSkipped(run)) {
    return ["已验活 · 未提交申诉", run?.egress_ip ? `IP ${run.egress_ip}` : null]
      .filter(Boolean)
      .join(" · ");
  }
  if (run?.official_state_after) {
    const official = `官方 ${OFFICIAL_LABEL[run.official_state_after] || run.official_state_after}`;
    return [official, run.egress_ip ? `IP ${run.egress_ip}` : null]
      .filter(Boolean)
      .join(" · ");
  }
  return item.message || STATUS_LABEL[item.status];
}

function showAppealState(run: CheckRun | null): boolean {
  if (!run?.appeal_state_after) return false;
  if (
    run.official_state_after === "ACTIVE" &&
    run.appeal_state_after === "NOT_SUBMITTED"
  ) {
    return false;
  }
  return true;
}

function DetailValue({
  label,
  value,
  icon,
  mono = false,
}: {
  label: string;
  value: string;
  icon?: ReactNode;
  mono?: boolean;
}) {
  return (
    <div className="min-w-0">
      <div className="flex items-center gap-1 text-[10px] text-muted-foreground">
        {icon}
        {label}
      </div>
      <div
        className={`mt-1 truncate text-[11px] font-medium text-foreground/90 ${
          mono ? "mono" : ""
        }`}
        title={value}
      >
        {value}
      </div>
    </div>
  );
}

function StateTransition({ item }: { item: OperationItem }) {
  const run = item.run;
  const before = run?.official_state_before ?? null;
  const after = run?.official_state_after ?? null;
  const skippedAppeal = appealSkipped(run);
  const appealRun =
    run?.run_type === "check_and_appeal" || run?.run_type === "appeal_only";
  const submitted = Boolean(run?.appeal_submitted);
  const appealAfter = showAppealState(run) ? run?.appeal_state_after ?? null : null;
  const unavailableText =
    item.status === "SKIPPED" ||
    item.status === "FAILED" ||
    item.status === "TIMEOUT"
      ? "本次未产生官方状态结果"
      : "等待任务探测结果";

  return (
    <div
      className={`grid grid-cols-1 gap-3 ${
        appealAfter || skippedAppeal ? "sm:grid-cols-2" : "sm:grid-cols-1"
      }`}
    >
      <div className="rounded-2xl bg-muted/35 px-3.5 py-3">
        <div className="text-[10px] font-medium tracking-wide text-muted-foreground">
          官方状态
        </div>
        <div className="mt-2 flex min-h-6 flex-wrap items-center gap-1.5">
          {before ? <OfficialStateBadge state={before} /> : null}
          {before && after ? (
            <span className="px-0.5 text-[11px] text-muted-foreground">→</span>
          ) : null}
          {after ? (
            <OfficialStateBadge state={after} />
          ) : before ? (
            <span className="text-[11px] text-muted-foreground">探测中…</span>
          ) : (
            <span className="text-[11px] text-muted-foreground">
              {unavailableText}
            </span>
          )}
        </div>
      </div>

      {appealAfter || skippedAppeal ? (
        <div className="rounded-2xl bg-muted/35 px-3.5 py-3">
          <div className="text-[10px] font-medium tracking-wide text-muted-foreground">
            {appealRun ? "本次申诉" : "申诉进度"}
          </div>
          <div className="mt-2 flex min-h-6 flex-wrap items-center gap-1.5">
            {skippedAppeal ? (
              <span className="inline-flex items-center rounded-full bg-amber-500/18 px-2 py-0.5 text-[10px] font-semibold text-amber-800 dark:text-amber-300">
                本次未提交
              </span>
            ) : null}
            {appealAfter ? (
              <>
                {skippedAppeal ? (
                  <span className="text-[10px] text-muted-foreground">账号当前</span>
                ) : null}
                <AppealStateValueBadge state={appealAfter} />
              </>
            ) : null}
          </div>
          {skippedAppeal ? (
            <div className="mt-1 text-[10px] leading-4 text-amber-800/90 dark:text-amber-300/90">
              {appealSkipLabel(run)}
            </div>
          ) : appealRun && submitted ? (
            <div className="mt-1 text-[10px] leading-4 text-emerald-700 dark:text-emerald-300">
              本次已取得 UA1Goc 回执
              {run?.rpc_outcome_raw !== null && run?.rpc_outcome_raw !== undefined
                ? `（outcome=${run.rpc_outcome_raw}）`
                : ""}
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

function outcomeDetail(raw: number | null | undefined): string {
  if (raw === 1) return "官方回执：申诉已提交，等待复核。";
  if (raw === 2) return "官方回执：账号已恢复访问，无需申诉。";
  if (raw === 3) return "官方回执：申诉已通过，账号已恢复。";
  return "官方已返回 UA1Goc 回执。";
}

function AppealResultNotice({ item }: { item: OperationItem }) {
  const run = item.run;
  if (!run) return null;
  if (appealSkipped(run)) {
    return (
      <div className="flex items-start gap-2.5 rounded-2xl bg-amber-500/12 px-4 py-3 text-amber-800 dark:text-amber-300">
        <AlertTriangle className="mt-0.5 size-4 shrink-0" />
        <div className="min-w-0">
          <div className="text-xs font-semibold">本次未提交申诉</div>
          <div className="mt-1 text-[11px] leading-5">
            官方状态仍为 Suspended，{appealSkipLabel(run)}。上方“已受理·待复核”只是账号的历史申诉状态，并非本次提交结果；可重新点击“验活并自动申诉”或“强制提交申诉”。
          </div>
        </div>
      </div>
    );
  }
  return null;
}

function Notice({ item }: { item: OperationItem }) {
  const run = item.run;
  if (
    !run?.error_message &&
    !run?.error_code &&
    item.status !== "FAILED" &&
    item.status !== "TIMEOUT" &&
    item.status !== "SKIPPED"
  ) {
    return null;
  }

  const skipped = item.status === "SKIPPED";
  const timeout = item.status === "TIMEOUT";
  const wrapClass = skipped
    ? "bg-muted/55 text-muted-foreground"
    : timeout
      ? "bg-amber-500/12 text-amber-800 dark:text-amber-300"
      : "bg-rose-500/10 text-rose-700 dark:text-rose-300";
  const title = skipped
    ? "未派发原因"
    : timeout
      ? "等待结果超时"
      : "失败原因";

  return (
    <div className={`flex items-start gap-3 rounded-2xl px-4 py-3 ${wrapClass}`}>
      <div className="mt-0.5 shrink-0">
        {skipped ? (
          <Ban className="size-4" />
        ) : timeout ? (
          <Clock3 className="size-4" />
        ) : (
          <AlertTriangle className="size-4" />
        )}
      </div>
      <div className="min-w-0 flex-1">
        <div className="text-xs font-semibold">{title}</div>
        <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] leading-5">
          {run?.error_code ? (
            <code className="rounded-md bg-black/8 px-1.5 py-0.5 mono text-[10px] font-semibold">
              {run.error_code}
            </code>
          ) : null}
          <span className="break-words">
            {run?.error_message || item.message || "任务未返回更多说明。"}
          </span>
        </div>
      </div>
    </div>
  );
}

const SCREENSHOT_LABEL: Record<string, string> = {
  appeal_submitted: "申诉提交回执",
  login_appeal_page: "登录落地页",
  captcha_gate: "人机验证页面",
  status_active: "状态正常",
  scheduled_check: "定期验活",
};

function screenshotLabel(eventType: string | undefined, index: number): string {
  if (!eventType) return `执行截图 ${index + 1}`;
  return SCREENSHOT_LABEL[eventType] || `执行截图 ${index + 1}`;
}

function ItemDetails({
  item,
  onCreatePreview,
}: {
  item: OperationItem;
  onCreatePreview: (src: string, caption: string) => void;
}) {
  const run = item.run;
  const screenshots =
    run?.screenshots && run.screenshots.length > 0
      ? run.screenshots
      : (run?.screenshot_ids ?? []).map((id) => ({
          id,
          event_type: "",
          note: null,
        }));

  return (
    <div className="space-y-3">
      <StateTransition item={item} />
      <AppealResultNotice item={item} />
      <Notice item={item} />

      {run ? (
        <>
          <div className="grid grid-cols-2 gap-x-4 gap-y-4 rounded-2xl bg-muted/35 p-4 sm:grid-cols-4">
            <DetailValue
              icon={<Cpu className="size-3" />}
              label="执行引擎"
              value={engineLabel(run.engine)}
            />
            <DetailValue
              icon={<Globe2 className="size-3" />}
              label="出口 IP"
              mono
              value={run.egress_ip || "—"}
            />
            <DetailValue
              icon={<Clock3 className="size-3" />}
              label="开始时间"
              value={formatDateTime(run.started_at)}
            />
            <DetailValue
              icon={<Clock3 className="size-3" />}
              label="耗时"
              value={durationLabel(run, item.status)}
            />
          </div>

          <div className="flex flex-wrap gap-1.5 text-[10px]">
            {run.used_browser_login ? (
              <Badge className="h-5 px-2 text-[10px]" variant="secondary">
                有头 Chrome
              </Badge>
            ) : null}
            {run.captcha_triggered ? (
              <Badge className="h-5 px-2 text-[10px]" variant="secondary">
                已触发人机验证
              </Badge>
            ) : null}
            {run.rpc_http_status !== null ? (
              <Badge className="h-5 px-2 mono text-[10px]" variant="secondary">
                HTTP {run.rpc_http_status}
              </Badge>
            ) : null}
            {run.rpc_state_raw !== null ? (
              <Badge className="h-5 px-2 mono text-[10px]" variant="secondary">
                x1XYxc={run.rpc_state_raw}
              </Badge>
            ) : null}
            {run.rpc_outcome_raw !== null ? (
              <Badge className="h-5 px-2 mono text-[10px]" variant="secondary">
                UA1Goc={run.rpc_outcome_raw}
              </Badge>
            ) : null}
          </div>
        </>
      ) : !isTerminalItemStatus(item.status) ? (
        <div className="rounded-2xl bg-muted/35 px-4 py-3 text-[11px] leading-5 text-muted-foreground">
          任务已进入执行队列，正在等待 Worker 返回本次运行记录与出口信息。
        </div>
      ) : null}

      {screenshots.length > 0 ? (
        <div>
          <div className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold text-foreground/85">
            <Camera className="size-3.5" />
            留证截图 ({screenshots.length})
          </div>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
            {screenshots.map((shot, index) => {
              const src = `/api/screenshots/${shot.id}/image`;
              const caption = screenshotLabel(shot.event_type, index);
              return (
                <div key={shot.id} className="min-w-0">
                  <button
                    type="button"
                    className="group block w-full overflow-hidden rounded-xl bg-muted text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    onClick={() => onCreatePreview(src, `${item.email} · ${caption}`)}
                  >
                    <img
                      alt={`${item.email} ${caption}`}
                      className="h-24 w-full object-cover transition-transform duration-200 group-hover:scale-[1.03]"
                      loading="lazy"
                      src={src}
                    />
                  </button>
                  <div className="mt-1 truncate px-0.5 text-[10px] text-muted-foreground">
                    {caption}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      ) : null}

      {run?.log_lines ? (
        <details className="group rounded-2xl bg-muted/35 px-4 py-3">
          <summary className="flex cursor-pointer list-none items-center justify-between text-[11px] font-semibold text-foreground/85 [&::-webkit-details-marker]:hidden">
            查看执行日志
            <ChevronDown className="size-3.5 transition-transform duration-200 group-open:rotate-180" />
          </summary>
          <pre className="mono mt-3 max-h-56 overflow-auto whitespace-pre-wrap rounded-xl bg-zinc-950 p-3 text-[10px] leading-5 text-zinc-200">
            {run.log_lines}
          </pre>
        </details>
      ) : null}
    </div>
  );
}

function BatchItem({
  item,
  expanded,
  onToggle,
  onCreatePreview,
  onOpenTakeover,
}: {
  item: OperationItem;
  expanded: boolean;
  onToggle: () => void;
  onCreatePreview: (src: string, caption: string) => void;
  onOpenTakeover?: (item: OperationItem) => void;
}) {
  const tone = itemTone(item);
  const skippedAppeal = appealSkipped(item.run);
  const toneClass =
    tone === "success"
      ? "bg-emerald-500/12 text-emerald-700 dark:text-emerald-300"
      : tone === "failure"
        ? "bg-rose-500/12 text-rose-700 dark:text-rose-300"
        : tone === "waiting"
          ? "bg-amber-500/15 text-amber-700 dark:text-amber-300"
          : tone === "warning"
            ? "bg-amber-500/18 text-amber-800 dark:text-amber-300"
          : tone === "skipped"
            ? "bg-muted text-muted-foreground"
            : "bg-brand/12 text-brand-ink";

  return (
    <div className="overflow-hidden rounded-2xl bg-muted/28">
      <div className="flex items-center gap-2.5 px-3.5 py-3">
        <button
          type="button"
          aria-expanded={expanded}
          className="flex min-w-0 flex-1 items-center gap-2.5 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring rounded-lg"
          onClick={onToggle}
        >
          <span className={`grid size-8 shrink-0 place-items-center rounded-xl ${toneClass}`}>
            <StatusGlyph status={item.status} className="size-3.5" />
          </span>
          <span className="min-w-0 flex-1">
            <span className="flex min-w-0 flex-wrap items-center gap-1.5">
              <span className="mono truncate text-[11px] font-semibold text-foreground">
                {item.email}
              </span>
              <span className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${toneClass}`}>
                {skippedAppeal ? "未提交申诉" : STATUS_LABEL[item.status]}
              </span>
            </span>
            <span className="mt-1 block truncate text-[10px] text-muted-foreground">
              {rowSummary(item)}
            </span>
          </span>
        </button>
        {item.status === "WAITING_CAPTCHA" && onOpenTakeover ? (
          <SmoothButton
            color="amber"
            onClick={() => onOpenTakeover(item)}
            size="xs"
            variant="soft"
          >
            <MonitorPlay />
            人工接管
          </SmoothButton>
        ) : null}
        <button
          type="button"
          aria-label={expanded ? `收起 ${item.email} 结果` : `展开 ${item.email} 结果`}
          className="grid size-7 shrink-0 place-items-center rounded-lg text-muted-foreground hover:bg-muted hover:text-foreground"
          onClick={onToggle}
        >
          <ChevronDown
            className={`size-3.5 transition-transform duration-200 ${
              expanded ? "rotate-180" : ""
            }`}
          />
        </button>
      </div>
      <AnimatePresence initial={false}>
        {expanded ? (
          <motion.div
            animate={{ height: "auto", opacity: 1 }}
            className="overflow-hidden"
            exit={{ height: 0, opacity: 0 }}
            initial={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.2, ease: [0.23, 1, 0.32, 1] }}
          >
            <div className="px-3.5 pb-4 pt-1">
              <ItemDetails item={item} onCreatePreview={onCreatePreview} />
            </div>
          </motion.div>
        ) : null}
      </AnimatePresence>
    </div>
  );
}

export function OperationResultDialog({
  operation,
  onClose,
  onOpenAccount,
  onOpenTakeover,
}: Props) {
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const [preview, setPreview] = useState<{ src: string; caption: string } | null>(
    null
  );
  const [showAllItems, setShowAllItems] = useState(false);
  const [renderedOperation, setRenderedOperation] = useState<OperationTask | null>(
    operation
  );

  const activeId = operation?.id ?? null;
  useEffect(() => {
    if (operation) setRenderedOperation(operation);
  }, [operation]);
  useEffect(() => {
    setExpandedId(null);
    setPreview(null);
    setShowAllItems(false);
  }, [activeId]);

  const view = operation ?? renderedOperation;
  const counts = useMemo(
    () =>
      view
        ? countStatuses(view.items)
        : countStatuses([]),
    [view]
  );
  const largeBatch = (view?.items.length ?? 0) > MAX_COLLAPSED_ITEMS;
  const orderedItems = useMemo(() => {
    if (!view) return [];
    if (!largeBatch) return view.items;
    return [...view.items].sort(
      (a, b) => itemPriority(a) - itemPriority(b)
    );
  }, [largeBatch, view]);

  if (!view) return null;

  const isOpen = operation !== null;
  const meta = ACTION_META[view.action];
  const dialogTitle =
    view.scope === "all" ? "一键验活并申诉" : meta.label;
  const tone = operationTone(view);
  const single = view.items.length === 1 ? view.items[0] : null;
  const visibleItems =
    largeBatch && !showAllItems
      ? orderedItems.slice(0, MAX_COLLAPSED_ITEMS)
      : orderedItems;
  const waitingItems = view.items.filter(
    (item) => item.status === "WAITING_CAPTCHA"
  );
  const pending = view.phase !== "done";
  const doneCount = view.items.filter((item) =>
    isTerminalItemStatus(item.status)
  ).length;

  const heroConfig: Record<
    Tone,
    { title: string; desc: string; wrap: string; iconWrap: string; icon: ReactNode }
  > = {
    running: {
      title: "任务执行中",
      desc: "已进入执行队列，结果返回后会在此自动更新。",
      wrap: "bg-brand/8",
      iconWrap: "bg-brand/12 text-brand-ink",
      icon: <LoaderCircle className="size-4 animate-spin" />,
    },
    waiting: {
      title: "需要人工完成人机验证",
      desc: "账号已暂停在原代理与会话中，完成接管验证后原任务会继续执行。",
      wrap: "bg-amber-500/12",
      iconWrap: "bg-amber-500/18 text-amber-700 dark:text-amber-300",
      icon: <MonitorPlay className="size-4" />,
    },
    success: {
      title: single ? "操作成功" : `已完成 ${counts.SUCCEEDED} 个账号`,
      desc: "结果已同步到账号队列与日志留证。",
      wrap: "bg-emerald-500/10",
      iconWrap: "bg-emerald-500/14 text-emerald-700 dark:text-emerald-300",
      icon: <CheckCircle2 className="size-4" />,
    },
    warning: {
      title: single ? "验活完成，但本次未提交申诉" : "部分账号本次未提交申诉",
      desc: "官方状态仍为 Suspended，本次没有取得 UA1Goc 申诉回执；历史申诉状态不等于本次提交结果。",
      wrap: "bg-amber-500/12",
      iconWrap: "bg-amber-500/18 text-amber-700 dark:text-amber-300",
      icon: <AlertTriangle className="size-4" />,
    },
    partial: {
      title: "部分完成，请查看明细",
      desc: "成功与失败/未派发项已在下方逐条列出。",
      wrap: "bg-amber-500/10",
      iconWrap: "bg-amber-500/16 text-amber-700 dark:text-amber-300",
      icon: <AlertTriangle className="size-4" />,
    },
    failure: {
      title: single ? "操作失败" : "任务执行失败",
      desc: "请查看错误码、失败原因与执行日志。",
      wrap: "bg-rose-500/10",
      iconWrap: "bg-rose-500/14 text-rose-700 dark:text-rose-300",
      icon: <XCircle className="size-4" />,
    },
    skipped: {
      title: "本次未派发",
      desc: "账号当前已有任务或正在等待人工验证，未重复派发。",
      wrap: "bg-muted/55",
      iconWrap: "bg-muted text-muted-foreground",
      icon: <Ban className="size-4" />,
    },
  };
  const hero = { ...heroConfig[tone] };
  const singleRun = single?.run ?? null;
  if (tone === "success" && singleRun) {
    if (
      singleRun.appeal_submitted &&
      (singleRun.run_type === "check_and_appeal" ||
        singleRun.run_type === "appeal_only")
    ) {
      hero.title = "本次申诉已提交";
      hero.desc = outcomeDetail(singleRun.rpc_outcome_raw);
    } else if (
      singleRun.run_type === "check_and_appeal" &&
      singleRun.official_state_after === "ACTIVE"
    ) {
      hero.title = "验活完成，账号正常";
      hero.desc = "官方状态为 Active，无需提交申诉。";
    }
  }

  const skippedAppealCount = view.items.filter((item) =>
    appealSkipped(item.run)
  ).length;
  const summaryChips = [
    {
      label: "成功",
      count: Math.max(0, counts.SUCCEEDED - skippedAppealCount),
      cls: "bg-emerald-500/12 text-emerald-700 dark:text-emerald-300",
    },
    {
      label: "未提交申诉",
      count: skippedAppealCount,
      cls: "bg-amber-500/18 text-amber-800 dark:text-amber-300",
    },
    { label: "失败", count: counts.FAILED + counts.TIMEOUT, cls: "bg-rose-500/12 text-rose-700 dark:text-rose-300" },
    { label: "等待人工", count: counts.WAITING_CAPTCHA, cls: "bg-amber-500/15 text-amber-700 dark:text-amber-300" },
    { label: "执行中", count: counts.QUEUED + counts.RUNNING, cls: "bg-brand/12 text-brand-ink" },
    { label: "未派发", count: counts.SKIPPED, cls: "bg-muted text-muted-foreground" },
  ].filter((chip) => chip.count > 0);

  const footer = (
    <div className="flex w-full flex-wrap items-center justify-between gap-2">
      <div className="text-[10px] leading-4 text-muted-foreground">
        {pending
          ? "关闭后在后台继续执行，完成或需要接管时会再次弹出结果。"
          : "结果已同步到账号队列与日志留证。"}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {single && onOpenAccount ? (
          <SmoothButton
            color="neutral"
            onClick={() => onOpenAccount(single.accountId)}
            size="sm"
            variant="outline"
          >
            查看账号详情
          </SmoothButton>
        ) : null}
        {waitingItems.length === 1 && onOpenTakeover ? (
          <SmoothButton
            color="amber"
            onClick={() => onOpenTakeover(waitingItems[0])}
            size="sm"
            variant="candy"
          >
            <MonitorPlay />
            打开人工接管
          </SmoothButton>
        ) : null}
        <SmoothButton
          color="neutral"
          onClick={onClose}
          size="sm"
          variant={pending ? "outline" : "solid"}
        >
          {pending ? "转入后台" : "知道了"}
        </SmoothButton>
      </div>
    </div>
  );

  return (
    <>
      <Dialog
        className="max-h-[92vh] overflow-y-auto rounded-2xl bg-card p-6 sm:max-w-2xl"
        description={
          single
            ? single.email
            : `${view.items.length} 个账号${
                view.scope === "all" ? "（全部导入）" : ""
              } · ${formatDateTime(view.startedAt)}`
        }
        footer={footer}
        onOpenChange={(next) => {
          if (!next) onClose();
        }}
        open={isOpen}
        title={dialogTitle}
      >
        <div className="space-y-4">
          <div className={`flex items-start gap-3 rounded-2xl px-4 py-3.5 ${hero.wrap}`}>
            <div className={`grid size-9 shrink-0 place-items-center rounded-xl ${hero.iconWrap}`}>
              {hero.icon}
            </div>
            <div className="min-w-0">
              <div className="text-sm font-semibold text-foreground">{hero.title}</div>
              <div className="mt-1 text-[11px] leading-5 text-muted-foreground">
                {hero.desc}
              </div>
            </div>
          </div>

          {pending && !single ? (
            <div className="flex items-center gap-2 text-[11px] text-muted-foreground">
              <span className="font-medium text-foreground/90">{doneCount}</span>
              <span>/ {view.items.length} 已完成</span>
              <span className="h-1 flex-1 overflow-hidden rounded-full bg-muted">
                <span
                  className="block h-full rounded-full bg-brand transition-[width] duration-500"
                  style={{
                    width: `${Math.round(
                      (doneCount / Math.max(1, view.items.length)) * 100
                    )}%`,
                  }}
                />
              </span>
            </div>
          ) : null}

          {!single && summaryChips.length > 0 ? (
            <div className="flex flex-wrap gap-1.5">
              {summaryChips.map((chip) => (
                <span
                  key={chip.label}
                  className={`rounded-full px-2.5 py-1 text-[10px] font-medium ${chip.cls}`}
                >
                  {chip.label} {chip.count}
                </span>
              ))}
            </div>
          ) : null}

          {single ? (
            <ItemDetails
              item={single}
              onCreatePreview={(src, caption) => setPreview({ src, caption })}
            />
          ) : (
            <div className="space-y-2">
              {visibleItems.map((item) => (
                <BatchItem
                  expanded={expandedId === item.accountId}
                  item={item}
                  key={item.accountId}
                  onCreatePreview={(src, caption) => setPreview({ src, caption })}
                  onOpenTakeover={onOpenTakeover}
                  onToggle={() =>
                    setExpandedId((current) =>
                      current === item.accountId ? null : item.accountId
                    )
                  }
                />
              ))}
              {largeBatch ? (
                <div className="flex justify-center pt-1">
                  <SmoothButton
                    color="neutral"
                    onClick={() => setShowAllItems((value) => !value)}
                    size="xs"
                    variant="outline"
                  >
                    {showAllItems
                      ? "收起账号明细"
                      : `显示全部 ${view.items.length} 个账号`}
                  </SmoothButton>
                </div>
              ) : null}
            </div>
          )}
        </div>
      </Dialog>

      <Lightbox
        alt="执行结果截图"
        caption={preview?.caption ?? ""}
        onClose={() => setPreview(null)}
        open={preview !== null}
        src={preview?.src ?? ""}
      />
    </>
  );
}
