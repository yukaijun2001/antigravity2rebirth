import {
  useCallback,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  Boxes,
  CheckCircle2,
  Clock3,
  Cpu,
  Database,
  Gauge,
  HardDrive,
  MemoryStick,
  RefreshCw,
  ServerCog,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { motion, useReducedMotion } from "motion/react";
import { api } from "../api/client";
import type {
  ResourceFilesystemStatus,
  ResourceStatus,
  SystemSettings,
} from "../types";
import { cn } from "../lib/utils";
import { spring } from "../lib/springs";
import BorderBeam from "./smoothui/border-beam";
import SmoothButton from "./smoothui/smooth-button";
import Switch from "./smoothui/switch";
import { toast } from "./smoothui/toast";

interface Props {
  form: SystemSettings;
  onChange: (patch: Partial<SystemSettings>) => void;
  refreshKey?: number;
}

const STATE_LABEL: Record<string, string> = {
  healthy: "运行正常",
  expanded: "已自动扩容",
  scaled: "内存已扩容",
  degraded: "需要关注",
  deferred: "等待安全窗口",
  dry_run: "演练模式",
  standby: "等待宿主机代理",
  stale: "状态已过期",
  ok: "正常",
  stable: "无需调整",
  planned: "已生成计划",
  failed: "执行失败",
  missing: "未找到容器",
  unmanaged: "未设置上限",
  high_watermark: "达到扩容水位",
  unsupported: "当前存储不支持自动扩容",
  disabled: "自动扩容已关闭",
  recreate_pending: "等待任务空闲后应用",
  recreated: "已应用新容量",
  budget_too_small: "宿主机内存预算不足",
};

const CONTAINER_LABEL: Record<string, string> = {
  backend: "Backend",
  postgres: "PostgreSQL",
  redis: "Redis",
};

const FILE_STATE_LABEL: Record<string, string> = {
  ...STATE_LABEL,
  missing: "路径不存在",
  ok: "水位正常",
};

const LEVEL_STYLE: Record<string, string> = {
  error: "bg-rose-500",
  warning: "bg-amber-500",
  info: "bg-brand",
};

function clampPercent(value: number): number {
  return Math.max(0, Math.min(100, Number.isFinite(value) ? value : 0));
}

function formatBytes(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "—";
  }
  const units = ["B", "KB", "MB", "GB", "TB", "PB"];
  let size = Math.max(0, value);
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024;
    unit += 1;
  }
  const digits = size >= 100 || unit === 0 ? 0 : size >= 10 ? 1 : 2;
  return `${size.toFixed(digits)} ${units[unit]}`;
}

function formatMemory(mb: number | null | undefined): string {
  if (mb === null || mb === undefined || !Number.isFinite(mb)) {
    return "—";
  }
  if (mb >= 1024) {
    return `${(mb / 1024).toFixed(mb >= 10240 ? 0 : 1)} GB`;
  }
  return `${Math.round(mb)} MB`;
}

function formatPercent(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "—";
  }
  return `${Math.round(value)}%`;
}

function formatTime(value: string | null | undefined): string {
  if (!value) {
    return "—";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(date);
}

function stateTone(state: string, available: boolean): string {
  if (!available || state === "stale" || state === "standby") {
    return "bg-slate-500/10 text-slate-600 dark:text-slate-300";
  }
  if (state === "failed" || state === "degraded") {
    return "bg-rose-500/12 text-rose-600 dark:text-rose-400";
  }
  if (state === "deferred" || state === "dry_run" || state === "planned") {
    return "bg-amber-500/12 text-amber-700 dark:text-amber-300";
  }
  return "bg-emerald-500/12 text-emerald-700 dark:text-emerald-300";
}

function UsageBar({
  value,
  tone = "brand",
}: {
  value: number;
  tone?: "brand" | "warn" | "danger";
}) {
  const reduced = useReducedMotion();
  const fill =
    tone === "danger"
      ? "bg-gradient-to-r from-rose-500 to-orange-400"
      : tone === "warn"
        ? "bg-gradient-to-r from-amber-500 to-yellow-400"
        : "bg-gradient-to-r from-brand to-brand-secondary";
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-foreground/[0.07]">
      <motion.div
        animate={{ width: `${clampPercent(value)}%` }}
        className={cn("h-full rounded-full", fill)}
        initial={false}
        transition={reduced ? { duration: 0 } : spring.moderate}
      />
    </div>
  );
}

function MetricTile({
  icon,
  label,
  value,
  detail,
}: {
  icon: ReactNode;
  label: string;
  value: string;
  detail: string;
}) {
  return (
    <div className="relative overflow-hidden rounded-xl bg-foreground/[0.028] px-3.5 py-3 ring-1 ring-foreground/[0.05]">
      <div className="flex items-center gap-1.5 text-[10px] font-medium text-muted-foreground">
        {icon}
        {label}
      </div>
      <div className="mt-1.5 truncate text-[17px] font-semibold tracking-[-0.02em] text-foreground">
        {value}
      </div>
      <div className="mt-0.5 truncate text-[10px] text-muted-foreground/80">
        {detail}
      </div>
    </div>
  );
}

function PolicyNumber({
  hint,
  label,
  max,
  min,
  onChange,
  suffix,
  value,
}: {
  hint: string;
  label: string;
  max: number;
  min: number;
  onChange: (value: number) => void;
  suffix: string;
  value: number;
}) {
  return (
    <label className="block rounded-xl bg-foreground/[0.025] px-3 py-2.5 ring-1 ring-foreground/[0.045]">
      <span className="block text-[10.5px] font-medium text-foreground">
        {label}
      </span>
      <span className="mt-1.5 flex items-center gap-2">
        <input
          className="smooth-input h-8 min-w-0 flex-1 px-2.5 text-xs tabular-nums"
          max={max}
          min={min}
          onChange={(event) => onChange(Number(event.target.value))}
          step={1}
          type="number"
          value={value}
        />
        <span className="w-10 shrink-0 text-right text-[10px] text-muted-foreground">
          {suffix}
        </span>
      </span>
      <span className="mt-1.5 block text-[9.5px] leading-relaxed text-muted-foreground/75">
        {hint}
      </span>
    </label>
  );
}

function FilesystemRow({ item }: { item: ResourceFilesystemStatus }) {
  const total = item.total_bytes || 1;
  const usedRatio = (item.used_bytes / total) * 100;
  const high = item.used_percent >= 85;
  const label = item.name === "data" ? "业务数据目录" : "Docker 数据目录";
  return (
    <motion.div
      animate={{ opacity: 1, y: 0 }}
      className="rounded-xl bg-foreground/[0.025] p-3 ring-1 ring-foreground/[0.045]"
      initial={{ opacity: 0, y: 4 }}
      transition={spring.fast}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5 text-[11.5px] font-medium text-foreground">
            <HardDrive className="size-3.5 text-brand-ink" />
            {label}
          </div>
          <div
            className="mt-1 truncate text-[10px] text-muted-foreground mono"
            title={item.mountpoint || item.path}
          >
            {item.mountpoint || item.path} · {item.fs_type || "未知文件系统"} ·{" "}
            {item.source || "未知设备"}
          </div>
        </div>
        <span
          className={cn(
            "shrink-0 rounded-full px-2 py-0.5 text-[9.5px] font-medium",
            stateTone(item.status, true)
          )}
        >
            {FILE_STATE_LABEL[item.status] ?? item.status}
        </span>
      </div>
      <div className="mt-2.5 flex items-end justify-between gap-2">
        <span className="text-[16px] font-semibold text-foreground tabular-nums">
          {formatPercent(item.used_percent)}
        </span>
        <span className="text-[10px] text-muted-foreground tabular-nums">
          {formatBytes(item.used_bytes)} / {formatBytes(item.total_bytes)} · 剩余{" "}
          {formatBytes(item.free_bytes)}
        </span>
      </div>
      <div className="mt-2">
        <UsageBar
          tone={high ? "danger" : item.used_percent >= 70 ? "warn" : "brand"}
          value={usedRatio}
        />
      </div>
      {item.message && (
        <div className="mt-2 flex items-start gap-1.5 text-[10px] leading-relaxed text-muted-foreground">
          {item.expanded ? (
            <ArrowUpRight className="mt-px size-3 shrink-0 text-emerald-500" />
          ) : (
            <ShieldCheck className="mt-px size-3 shrink-0 text-brand-ink" />
          )}
          <span className="min-w-0 break-words">
            {item.message}
            {item.expanded && item.added_bytes > 0
              ? ` · 本次增加 ${formatBytes(item.added_bytes)}`
              : ""}
          </span>
        </div>
      )}
    </motion.div>
  );
}

export const ResourceCapacityPanel: React.FC<Props> = ({
  form,
  onChange,
  refreshKey = 0,
}) => {
  const [status, setStatus] = useState<ResourceStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [requesting, setRequesting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const next = await api.getResourceStatus();
      setStatus(next);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 10_000);
    return () => window.clearInterval(timer);
  }, [refresh, refreshKey]);

  const handleReconcile = async () => {
    setRequesting(true);
    try {
      const result = await api.reconcileResources();
      toast.success("已通知宿主机资源代理", { description: result.message });
      await new Promise((resolve) => window.setTimeout(resolve, 900));
      await refresh();
    } catch (err) {
      toast.error("触发资源巡检失败", {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setRequesting(false);
    }
  };

  const live = Boolean(status?.available && !status.stale);
  const state = status?.state || "standby";
  const filesystems = status?.storage.filesystems ?? [];
  const peakStorage = filesystems.length
    ? Math.max(...filesystems.map((item) => item.used_percent || 0))
    : null;
  const memoryBudgetMb = status?.host.memory_budget_bytes
    ? Math.round(status.host.memory_budget_bytes / (1024 * 1024))
    : 0;
  const targetMemoryMb = status?.memory.target_total_mb ?? 0;
  const appliedMemoryMb = status?.memory.applied_total_mb ?? 0;
  const hostMemoryPercent = status?.host.used_percent;
  const events = status?.events?.slice(-5).reverse() ?? [];

  return (
    <BorderBeam
      active={live}
      className="rounded-2xl bg-gradient-to-br from-card via-card to-brand/[0.035] p-4 ring-1 ring-foreground/[0.06] sm:p-5"
      colorFrom="#6366f1"
      colorTo="#14b8a6"
      duration={7}
      radius={18}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 items-start gap-3">
          <motion.div
            animate={
              live
                ? { rotate: [0, 2, -2, 0] }
                : { rotate: 0 }
            }
            className="relative grid size-10 shrink-0 place-items-center rounded-xl bg-gradient-to-br from-brand via-brand to-brand-secondary text-on-brand shadow-[0_14px_28px_-14px_var(--color-brand)]"
            transition={{ duration: 5, ease: "easeInOut", repeat: Infinity }}
          >
            <ServerCog className="size-4.5" />
            <span className="absolute -right-0.5 -bottom-0.5 size-3 rounded-full border-2 border-card bg-emerald-500" />
          </motion.div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-sm font-semibold tracking-tight text-foreground">
                弹性资源扩容
              </h3>
              <span
                className={cn(
                  "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[9.5px] font-semibold",
                  stateTone(state, live)
                )}
              >
                <span
                  className={cn(
                    "size-1.5 rounded-full",
                    live
                      ? "bg-emerald-500"
                      : state === "failed"
                        ? "bg-rose-500"
                        : "animate-pulse bg-amber-500"
                  )}
                />
                {STATE_LABEL[state] ?? state}
              </span>
            </div>
            <p className="mt-1 max-w-xl text-[10.5px] leading-relaxed text-muted-foreground">
              {status?.message ||
                (loading
                  ? "正在读取宿主机容量状态…"
                  : "由宿主机代理按账号规模自动提升容器内存与数据盘容量。")}
            </p>
          </div>
        </div>
        <SmoothButton
          className="h-8 rounded-lg px-3 text-[11px]"
          color="accent"
          loading={requesting}
          onClick={() => void handleReconcile()}
          prefix={<RefreshCw className="size-3.5" />}
          size="xs"
          type="button"
          variant="soft"
        >
          立即巡检
        </SmoothButton>
      </div>

      {error && (
        <div className="mt-3 flex items-start gap-2 rounded-xl bg-rose-500/10 px-3 py-2 text-[10.5px] text-rose-600 ring-1 ring-rose-500/20 dark:text-rose-400">
          <AlertTriangle className="mt-px size-3.5 shrink-0" />
          <span className="break-words">资源状态读取失败：{error}</span>
        </div>
      )}

      {!live && !loading && (
        <div className="mt-3 flex items-start gap-2 rounded-xl bg-amber-500/[0.08] px-3 py-2.5 text-[10.5px] leading-relaxed text-amber-700 ring-1 ring-amber-500/20 dark:text-amber-300">
          <Clock3 className="mt-px size-3.5 shrink-0" />
          <span>
            {status?.stale
              ? `代理状态已过期，最后上报于 ${formatTime(status.generated_at)}。`
              : "尚未收到宿主机代理上报；Linux systemd 环境运行 deploy.sh 后会自动安装并启动。"}
          </span>
        </div>
      )}

      <div className="mt-4 grid grid-cols-2 gap-2.5 lg:grid-cols-4">
        <MetricTile
          detail={
            status?.account_count === null || status?.account_count === undefined
              ? "等待代理读取"
              : "已纳入容量计算"
          }
          icon={<Boxes className="size-3" />}
          label="账号规模"
          value={
            status?.account_count === null || status?.account_count === undefined
              ? "—"
              : status.account_count.toLocaleString("zh-CN")
          }
        />
        <MetricTile
          detail={`预算 ${formatMemory(memoryBudgetMb)} · 预算占比 ${form.resource_max_host_memory_percent}%`}
          icon={<MemoryStick className="size-3" />}
          label="容器内存"
          value={
            appliedMemoryMb > 0 || targetMemoryMb > 0
              ? formatMemory(Math.max(appliedMemoryMb, targetMemoryMb))
              : "—"
          }
        />
        <MetricTile
          detail={`宿主机安全上限 ${form.resource_max_host_memory_percent}%`}
          icon={<Cpu className="size-3" />}
          label="宿主机内存"
          value={formatPercent(hostMemoryPercent)}
        />
        <MetricTile
          detail={`水位 ${form.resource_disk_high_watermark_percent}% · 目标 ${form.resource_disk_target_percent}%`}
          icon={<Database className="size-3" />}
          label="最高磁盘占用"
          value={formatPercent(peakStorage)}
        />
      </div>

      <div className="mt-4 grid grid-cols-1 gap-3 lg:grid-cols-2">
        <section className="rounded-xl bg-card/65 p-3.5 ring-1 ring-foreground/[0.055]">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-semibold text-foreground">
              <Gauge className="size-3.5 text-brand-ink" />
              容器内存上限
            </div>
            <span className="text-[9.5px] text-muted-foreground">
              目标 {formatMemory(targetMemoryMb)} / 已应用{" "}
              {formatMemory(appliedMemoryMb)}
            </span>
          </div>
          <div className="mt-3 space-y-2.5">
            {(status?.memory.containers ?? []).length > 0 ? (
              (status?.memory.containers ?? []).map((item) => (
                <div key={item.service}>
                  <div className="flex items-center justify-between gap-2 text-[10.5px]">
                    <span className="flex items-center gap-1.5 font-medium text-foreground">
                      <span className="size-1.5 rounded-full bg-brand" />
                      {CONTAINER_LABEL[item.service] ?? item.service}
                    </span>
                    <span className="text-muted-foreground tabular-nums">
                      {item.current_mb > 0
                        ? formatMemory(item.current_mb)
                        : "未限制"}
                      <span className="mx-1.5 text-muted-foreground/40">→</span>
                      <span className="font-medium text-foreground">
                        {formatMemory(item.target_mb)}
                      </span>
                    </span>
                  </div>
                  <div className="mt-1.5">
                    <UsageBar
                      tone={
                        item.state === "failed"
                          ? "danger"
                          : item.state === "planned"
                            ? "warn"
                            : "brand"
                      }
                      value={
                        item.target_mb > 0
                          ? (item.current_mb / item.target_mb) * 100
                          : 100
                      }
                    />
                  </div>
                  <div className="mt-1 text-[9.5px] text-muted-foreground">
                    {STATE_LABEL[item.state] ?? item.state}
                    {item.message ? ` · ${item.message}` : ""}
                  </div>
                </div>
              ))
            ) : (
              <div className="rounded-lg bg-foreground/[0.025] px-3 py-4 text-center text-[10.5px] text-muted-foreground">
                等待宿主机代理上报容器资源
              </div>
            )}
          </div>

          <div className="mt-3 rounded-xl bg-foreground/[0.025] px-3 py-2.5 ring-1 ring-foreground/[0.04]">
            <div className="flex items-center justify-between gap-2">
              <span className="flex items-center gap-1.5 text-[10.5px] font-medium text-foreground">
                <Sparkles className="size-3.5 text-brand-ink" />
                Chrome 共享内存
              </span>
              <span className="text-[10px] text-muted-foreground tabular-nums">
                {status?.shm.current_gb ?? 0} GB
                <span className="mx-1.5 text-muted-foreground/40">→</span>
                <span className="font-medium text-foreground">
                  {status?.shm.desired_gb ??
                    Math.max(2, form.browser_concurrency + 1)}{" "}
                  GB
                </span>
              </span>
            </div>
            <div className="mt-1.5 text-[9.5px] leading-relaxed text-muted-foreground">
              {status?.shm.message ||
                `按有头 Chrome 并发 ${form.browser_concurrency} 自动计算，任务空闲时平滑重建。`}
            </div>
          </div>
        </section>

        <section className="rounded-xl bg-card/65 p-3.5 ring-1 ring-foreground/[0.055]">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-semibold text-foreground">
              <HardDrive className="size-3.5 text-brand-ink" />
              自动扩容磁盘
            </div>
            <span className="text-[9.5px] text-muted-foreground">
              {status?.storage.message || "按水位自动扩展宿主卷"}
            </span>
          </div>
          <div className="mt-3 space-y-2.5">
            {filesystems.length > 0 ? (
              filesystems.map((item) => (
                <FilesystemRow
                  item={item}
                  key={`${item.name}-${item.path}`}
                />
              ))
            ) : (
              <div className="rounded-xl bg-foreground/[0.025] px-3 py-7 text-center text-[10.5px] text-muted-foreground">
                等待宿主机代理采集磁盘水位
              </div>
            )}
          </div>
        </section>
      </div>

      {events.length > 0 && (
        <div className="mt-3 rounded-xl bg-foreground/[0.022] px-3.5 py-3 ring-1 ring-foreground/[0.045]">
          <div className="flex items-center gap-2 text-[10.5px] font-semibold text-foreground">
            <Activity className="size-3.5 text-brand-ink" />
            最近扩容记录
          </div>
          <div className="mt-2 space-y-1.5">
            {events.map((event, index) => (
              <div
                className="flex items-start gap-2 text-[10px] text-muted-foreground"
                key={`${event.time}-${index}`}
              >
                <span
                  className={cn(
                    "mt-1 size-1.5 shrink-0 rounded-full",
                    LEVEL_STYLE[event.level] ?? "bg-brand"
                  )}
                />
                <span className="min-w-0 flex-1 break-words">
                  {event.message}
                </span>
                <span className="shrink-0 tabular-nums text-muted-foreground/65">
                  {formatTime(event.time)}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="mt-4 border-t border-foreground/[0.07] pt-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="text-xs font-semibold text-foreground">
              自动扩容策略
            </div>
            <p className="mt-0.5 text-[10px] text-muted-foreground">
              指标按账号数、浏览器并发和宿主容量实时计算；保存后立即触发下一轮巡检。
            </p>
          </div>
          <label className="flex cursor-pointer items-center gap-2.5 rounded-full bg-brand/[0.075] px-3 py-1.5 text-[10.5px] font-medium text-brand-ink">
            <span>开启自动扩容</span>
            <Switch
              aria-label="开启自动扩容"
              checked={form.resource_autoscale_enabled}
              onCheckedChange={(checked) =>
                onChange({ resource_autoscale_enabled: checked })
              }
            />
          </label>
        </div>

        <div className="mt-3 grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
          <PolicyNumber
            hint="代理在空闲窗口检查容量"
            label="巡检间隔"
            max={3600}
            min={30}
            onChange={(value) =>
              onChange({ resource_check_interval_seconds: value })
            }
            suffix="秒"
            value={form.resource_check_interval_seconds}
          />
          <PolicyNumber
            hint="零账号时保留的基础内存预算"
            label="基础内存预算"
            max={65536}
            min={2048}
            onChange={(value) => onChange({ resource_memory_base_mb: value })}
            suffix="MB"
            value={form.resource_memory_base_mb}
          />
          <PolicyNumber
            hint="账号规模每增加 1,000 个追加"
            label="账号扩容增量"
            max={65536}
            min={0}
            onChange={(value) =>
              onChange({ resource_memory_per_1000_accounts_mb: value })
            }
            suffix="MB"
            value={form.resource_memory_per_1000_accounts_mb}
          />
          <PolicyNumber
            hint="每个有头 Chrome 并发预留"
            label="浏览器并发内存"
            max={8192}
            min={128}
            onChange={(value) =>
              onChange({ resource_browser_memory_mb: value })
            }
            suffix="MB"
            value={form.resource_browser_memory_mb}
          />
          <PolicyNumber
            hint="容器内存总和不超过宿主机比例"
            label="宿主机内存上限"
            max={90}
            min={20}
            onChange={(value) =>
              onChange({ resource_max_host_memory_percent: value })
            }
            suffix="%"
            value={form.resource_max_host_memory_percent}
          />
          <PolicyNumber
            hint="达到该水位才触发磁盘扩容"
            label="磁盘扩容水位"
            max={95}
            min={50}
            onChange={(value) =>
              onChange({ resource_disk_high_watermark_percent: value })
            }
            suffix="%"
            value={form.resource_disk_high_watermark_percent}
          />
          <PolicyNumber
            hint="扩容后希望回落到该水位以下"
            label="磁盘目标水位"
            max={90}
            min={30}
            onChange={(value) =>
              onChange({ resource_disk_target_percent: value })
            }
            suffix="%"
            value={form.resource_disk_target_percent}
          />
          <PolicyNumber
            hint="单轮最少扩展的磁盘步长"
            label="磁盘扩容步长"
            max={4096}
            min={1}
            onChange={(value) =>
              onChange({ resource_disk_expand_step_gb: value })
            }
            suffix="GB"
            value={form.resource_disk_expand_step_gb}
          />
        </div>

        {form.resource_disk_target_percent >=
          form.resource_disk_high_watermark_percent && (
          <div className="mt-2.5 flex items-start gap-1.5 text-[10px] text-amber-700 dark:text-amber-300">
            <AlertTriangle className="mt-px size-3.5 shrink-0" />
            目标水位应低于扩容水位，否则代理会拒绝本轮磁盘扩容。
          </div>
        )}
      </div>

      {status && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-[9.5px] text-muted-foreground/70">
          <span className="inline-flex items-center gap-1.5">
            <CheckCircle2 className="size-3" />
            {status.mode === "systemd"
              ? "宿主机 systemd 代理"
              : status.mode === "manual"
                ? "手动运行代理"
                : status.mode === "dry_run"
                  ? "演练模式"
                  : "未安装代理"}
            {status.hostname ? ` · ${status.hostname}` : ""}
          </span>
          <span>
            上次巡检 {formatTime(status.generated_at)} · 下次{" "}
            {formatTime(status.next_check_at)}
          </span>
        </div>
      )}
    </BorderBeam>
  );
};
