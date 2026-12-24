import {
  Fragment,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from "react";
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  ChevronRight,
  Clock3,
  FileText,
  FolderOpen,
  Globe,
  KeyRound,
  Layers,
  Lock,
  Mail,
  Network,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Upload,
  UserPlus,
  X,
} from "lucide-react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { api } from "../api/client";
import { useLiveTotp } from "../hooks/useLiveTotp";
import { spring } from "../lib/springs";
import { cn } from "../lib/utils";
import type { AccountGroup, ProxyEndpoint } from "../types";
import { Field, SelectInput, TextInput, ToggleCard } from "./import/ImportField";
import BorderBeam from "./smoothui/border-beam";
import ButtonCopy from "./smoothui/button-copy";
import Dialog, {
  DialogDescription,
  DialogTitle,
} from "./smoothui/dialog";
import SmoothButton from "./smoothui/smooth-button";
import {
  TabsIndicator,
  TabsList,
  TabsRoot,
  TabsTab,
} from "./smoothui/tabs";
import { toast } from "./smoothui/toast";

interface Props {
  open: boolean;
  onClose: () => void;
  onImported: () => void;
  groups: AccountGroup[];
  proxies: ProxyEndpoint[];
}

type TabKey = "batch" | "single" | "totp";

const TABS = [
  { icon: Layers, label: "批量导入", shortLabel: "批量", value: "batch" },
  { icon: UserPlus, label: "单个添加", shortLabel: "单个", value: "single" },
  { icon: KeyRound, label: "TOTP 校验器", shortLabel: "TOTP", value: "totp" },
] as const satisfies ReadonlyArray<{
  icon: typeof Layers;
  label: string;
  shortLabel: string;
  value: TabKey;
}>;

const HERO_FORMATS = ["邮箱----密码", "CSV", "JSON", "TOTP Secret"];

const FORM_ID: Record<TabKey, string> = {
  batch: "batch-import-form",
  single: "single-account-form",
  totp: "totp-calculator-form",
};

const PRIMARY_LABEL: Record<TabKey, string> = {
  batch: "开始批量导入",
  single: "添加账号",
  totp: "计算 6 位码",
};

export const ImportModal: React.FC<Props> = ({
  open,
  onClose,
  onImported,
  groups,
  proxies,
}) => {
  const shouldReduceMotion = useReducedMotion();
  const bodyRef = useRef<HTMLDivElement>(null);

  const [tab, setTab] = useState<TabKey>("batch");
  const [rawText, setRawText] = useState("");
  const [delimiter, setDelimiter] = useState("----");
  const [groupId, setGroupId] = useState<string>("");
  const [autoAssignProxy, setAutoAssignProxy] = useState(true);
  const [overwriteExisting, setOverwriteExisting] = useState(true);
  const [recheckHours, setRecheckHours] = useState("");

  // Single account state
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [totpSecret, setTotpSecret] = useState("");
  const [proxyId, setProxyId] = useState<string>("");
  const [customProxy, setCustomProxy] = useState("");
  const [notes, setNotes] = useState("");

  // TOTP calculator
  const [calcSecret, setCalcSecret] = useState("");
  const [calcStarted, setCalcStarted] = useState(false);

  const [submitting, setSubmitting] = useState(false);
  const [message, setMessage] = useState<{
    type: "ok" | "err";
    text: string;
  } | null>(null);
  const [importErrors, setImportErrors] = useState<
    Array<Record<string, unknown>>
  >([]);

  const batchStats = useMemo(() => {
    const lines = rawText
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean);
    const first = lines[0] ?? "";
    const trimmedDelimiter = delimiter.trim() || "----";
    let format = "文本";
    if (first.startsWith("{") || first.startsWith("[")) {
      format = "JSON";
    } else if (first.includes(trimmedDelimiter)) {
      format = "分隔文本";
    } else if (first.includes(",")) {
      format = "CSV";
    }
    return { count: lines.length, format };
  }, [delimiter, rawText]);

  const activeFormId = FORM_ID[tab];

  const calcLive = useLiveTotp({
    enabled:
      open &&
      tab === "totp" &&
      calcStarted &&
      calcSecret.trim().length > 0,
    fetcher: () => api.previewTotp(calcSecret),
    onError: (err, willRetry) => {
      if (!willRetry) {
        setCalcStarted(false);
        setMessage({
          type: "err",
          text: err instanceof Error ? err.message : String(err),
        });
      }
    },
    resetKey: `${calcSecret}:${calcStarted ? "run" : "idle"}`,
  });
  const calcResult = calcLive.totp;
  const liveRemaining = calcLive.remaining;

  useEffect(() => {
    if (open) {
      setMessage(null);
      setImportErrors([]);
    }
  }, [open]);

  useEffect(() => {
    bodyRef.current?.scrollTo({ top: 0 });
  }, [tab]);

  const handleBatchSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setMessage(null);
    setImportErrors([]);
    try {
      const res = await api.batchImportAccounts({
        raw_text: rawText,
        delimiter: delimiter || "----",
        group_id: groupId ? Number(groupId) : null,
        auto_assign_proxy: autoAssignProxy,
        overwrite_existing: overwriteExisting,
        recheck_interval_hours: recheckHours ? Number(recheckHours) : null,
      });
      setMessage({
        type: "ok",
        text: `导入完成：新增 ${res.created} 个，更新 ${res.updated} 个，跳过 ${res.skipped} 个，错误 ${res.errors.length} 条。`,
      });
      toast.success(`批量导入完成：新增 ${res.created}，更新 ${res.updated}`);
      setImportErrors(res.errors);
      onImported();
      if (res.errors.length === 0) {
        setRawText("");
      }
    } catch (err) {
      setMessage({
        type: "err",
        text: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setSubmitting(false);
    }
  };

  const handleSingleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setMessage(null);
    try {
      await api.createAccount({
        email,
        password,
        totp_secret: totpSecret || null,
        group_id: groupId ? Number(groupId) : null,
        proxy_id: proxyId ? Number(proxyId) : null,
        custom_proxy_url: customProxy || null,
        recheck_interval_hours: recheckHours ? Number(recheckHours) : null,
        notes: notes || null,
      });
      setMessage({ type: "ok", text: `账号 ${email} 创建成功` });
      toast.success(`账号 ${email} 已添加到平台`);
      setEmail("");
      setPassword("");
      setTotpSecret("");
      setCustomProxy("");
      setNotes("");
      onImported();
    } catch (err) {
      setMessage({
        type: "err",
        text: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setSubmitting(false);
    }
  };

  const handleCalcTotp = (e?: FormEvent) => {
    e?.preventDefault();
    if (!calcSecret.trim()) {
      setMessage({ type: "err", text: "请先粘贴 Base32 TOTP Secret。" });
      return;
    }
    setMessage(null);
    if (!calcStarted) {
      setCalcStarted(true);
    }
  };

  const footerHint =
    tab === "batch"
      ? batchStats.count > 0
        ? `将导入 ${batchStats.count} 行 · 自动跳过空行`
        : "粘贴多行文本，支持 CSV / JSON 自动解析"
      : tab === "single"
        ? "凭据写入后可随时验活并申诉"
        : "RFC 6238 · 30 秒周期 · 密钥仅本地计算";

  const hero = (
    <div className="import-hero relative overflow-hidden px-5 pt-5 pb-4 sm:px-8 sm:pt-7 sm:pb-5">
      <div
        aria-hidden="true"
        className="import-hero-grid pointer-events-none absolute inset-0"
      />
      <motion.div
        aria-hidden="true"
        animate={
          shouldReduceMotion
            ? undefined
            : { opacity: [0.55, 0.9, 0.55], scale: [1, 1.16, 1] }
        }
        className="pointer-events-none absolute -top-28 -right-16 size-64 rounded-full bg-brand/20 blur-3xl"
        transition={{ duration: 7, ease: "easeInOut", repeat: Infinity }}
      />
      <motion.div
        aria-hidden="true"
        animate={shouldReduceMotion ? undefined : { rotate: 360 }}
        className="pointer-events-none absolute top-7 right-16 size-16 rounded-[22px] bg-gradient-to-br from-brand/20 via-transparent to-brand-secondary/20 blur-[1px]"
        transition={{ duration: 24, ease: "linear", repeat: Infinity }}
      />

      <div className="relative flex items-start gap-3.5 pr-10 sm:gap-4">
        <motion.div
          animate={shouldReduceMotion ? undefined : { y: [0, -3, 0] }}
          className="relative grid size-11 shrink-0 place-items-center rounded-2xl bg-gradient-to-br from-brand via-brand to-brand-secondary text-on-brand shadow-[0_18px_36px_-16px_var(--color-brand)] sm:size-12"
          transition={{ duration: 4.5, ease: "easeInOut", repeat: Infinity }}
        >
          <Upload className="size-5" />
          <span className="pointer-events-none absolute inset-0 rounded-2xl ring-1 ring-white/25 ring-inset" />
          <motion.span
            aria-hidden="true"
            animate={shouldReduceMotion ? undefined : { rotate: 360 }}
            className="pointer-events-none absolute -inset-1.5 rounded-[20px] border border-dashed border-brand/35"
            transition={{ duration: 18, ease: "linear", repeat: Infinity }}
          />
        </motion.div>

        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
            <DialogTitle className="bg-gradient-to-r from-foreground via-brand-ink to-brand-secondary bg-clip-text text-[21px] leading-tight font-bold tracking-tight text-transparent sm:text-[24px]">
              批量导入账号
            </DialogTitle>
            <span className="inline-flex items-center gap-1.5 rounded-full bg-brand/10 px-2.5 py-1 text-[10px] font-semibold tracking-wide text-brand-ink">
              <span className="relative flex size-1.5">
                <span className="absolute inline-flex size-full animate-ping rounded-full bg-brand opacity-60 motion-reduce:hidden" />
                <span className="relative inline-flex size-1.5 rounded-full bg-brand" />
              </span>
              本地 TOTP 已就绪
            </span>
          </div>
          <DialogDescription className="mt-1.5 max-w-xl text-[11.5px] leading-relaxed text-muted-foreground sm:text-[12px]">
            粘贴凭据即可入库，自动识别邮箱----密码、CSV 与 JSON；
            TOTP 动态码全程在本机后端计算。
          </DialogDescription>
          <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
            {HERO_FORMATS.map((format, index) => (
              <motion.span
                animate={{ opacity: 1, y: 0 }}
                className="inline-flex items-center gap-1.5 rounded-full bg-foreground/[0.045] px-2 py-0.5 text-[10px] font-medium text-muted-foreground/85"
                initial={
                  shouldReduceMotion ? { opacity: 1 } : { opacity: 0, y: 4 }
                }
                key={format}
                transition={{
                  delay: shouldReduceMotion ? 0 : 0.08 + index * 0.045,
                  duration: 0.24,
                  ease: "easeOut",
                }}
              >
                <span className="size-1 rounded-full bg-brand/70" />
                {format}
              </motion.span>
            ))}
          </div>
        </div>
      </div>
    </div>
  );

  return (
    <Dialog
      className="import-modal h-[min(760px,90dvh)] max-h-[92vh] flex flex-col gap-0 overflow-hidden rounded-[26px] bg-card p-0 sm:max-w-3xl"
      contentClassName="flex min-h-0 flex-1 flex-col"
      header={hero}
      onOpenChange={(next) => {
        if (!next) onClose();
      }}
      open={open}
      showCloseButton
    >
      <div className="relative shrink-0 px-5 sm:px-8">
        <TabsRoot
          onValueChange={(value) => {
            const next = value as TabKey;
            if (next === tab) {
              return;
            }
            setTab(next);
            setMessage(null);
          }}
          value={tab}
        >
          <TabsList
            activateOnFocus
            className="import-tab-list grid grid-cols-3 gap-1 rounded-2xl bg-foreground/[0.045] p-1.5 shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]"
            variant="segment"
          >
            <TabsIndicator className="rounded-xl border-0 bg-gradient-to-br from-brand to-brand-secondary shadow-[0_10px_24px_-12px_var(--color-brand),inset_0_1px_0_rgba(255,255,255,0.25)] dark:bg-transparent" />
            {TABS.map((item) => {
              const Icon = item.icon;
              const active = tab === item.value;
              return (
                <TabsTab
                  className="group/tab relative z-10 flex h-9 min-w-0 items-center justify-center gap-1.5 rounded-xl px-1.5 text-[11.5px] font-medium text-muted-foreground transition-colors duration-200 hover:text-foreground data-active:text-on-brand data-active:hover:text-on-brand data-disabled:opacity-55 sm:gap-2 sm:text-[12.5px]"
                  disabled={submitting}
                  key={item.value}
                  value={item.value}
                >
                  <motion.span
                    animate={
                      shouldReduceMotion
                        ? undefined
                        : active
                          ? { rotate: [0, -9, 0], scale: 1.12, y: -0.5 }
                          : { rotate: 0, scale: 1, y: 0 }
                    }
                    className="inline-flex shrink-0"
                    transition={spring.moderate}
                  >
                    <Icon className="size-3.5" />
                  </motion.span>
                  <span className="truncate sm:hidden">{item.shortLabel}</span>
                  <span className="truncate hidden sm:inline">{item.label}</span>
                </TabsTab>
              );
            })}
          </TabsList>
        </TabsRoot>
      </div>

      <div
        className="import-body relative min-h-0 flex-1 overflow-y-auto overscroll-contain px-5 py-4 sm:px-8"
        ref={bodyRef}
      >
        <AnimatePresence initial={false} mode="wait">
          {message ? (
            <motion.div
              animate={{ opacity: 1, scale: 1, y: 0 }}
              className={cn(
                "mb-3 flex items-start gap-2.5 rounded-2xl px-3.5 py-2.5 text-[11.5px] leading-relaxed",
                message.type === "ok"
                  ? "bg-emerald-500/10 text-emerald-700 shadow-[inset_0_0_0_1px_color-mix(in_oklab,var(--color-success)_24%,transparent)] dark:text-emerald-300"
                  : "bg-rose-500/10 text-rose-700 shadow-[inset_0_0_0_1px_color-mix(in_oklab,var(--color-destructive)_24%,transparent)] dark:text-rose-300"
              )}
              exit={{ opacity: 0, scale: 0.985, y: -6 }}
              initial={{ opacity: 0, scale: 0.985, y: -8 }}
              key={message.text}
              role={message.type === "ok" ? "status" : "alert"}
              transition={spring.moderate}
            >
              <span
                className={cn(
                  "mt-px grid size-5 shrink-0 place-items-center rounded-full",
                  message.type === "ok"
                    ? "bg-emerald-500/15"
                    : "bg-rose-500/15"
                )}
              >
                {message.type === "ok" ? (
                  <CheckCircle2 className="size-3.5" />
                ) : (
                  <AlertCircle className="size-3.5" />
                )}
              </span>
              <span className="min-w-0 break-words">{message.text}</span>
            </motion.div>
          ) : null}
        </AnimatePresence>

        <AnimatePresence initial={false} mode="wait">
          {tab === "batch" && (
            <motion.form
              animate={{ filter: "blur(0px)", opacity: 1, scale: 1, y: 0 }}
              className="space-y-3"
              exit={{ filter: "blur(4px)", opacity: 0, scale: 0.99, y: -8 }}
              id={FORM_ID.batch}
              initial={
                shouldReduceMotion
                  ? { opacity: 0 }
                  : {
                      filter: "blur(6px)",
                      opacity: 0,
                      scale: 0.985,
                      y: 12,
                    }
              }
              key="batch"
              onSubmit={handleBatchSubmit}
              transition={shouldReduceMotion ? { duration: 0 } : spring.moderate}
            >
              <div className="import-panel relative rounded-2xl bg-foreground/[0.028] p-3 shadow-[inset_0_1px_0_rgba(255,255,255,0.035)] transition-shadow duration-300 focus-within:shadow-[inset_0_1px_0_rgba(255,255,255,0.05),0_18px_44px_-30px_var(--color-brand)] sm:p-3.5">
                <div className="mb-2.5 flex items-center justify-between gap-2.5">
                  <label
                    className="flex min-w-0 items-center gap-2 text-[12px] font-medium text-foreground/85"
                    htmlFor="batch-raw-text"
                  >
                    <span className="grid size-6 shrink-0 place-items-center rounded-lg bg-brand/10 text-brand-ink">
                      <FileText className="size-3.5" />
                    </span>
                    <span className="truncate">批量文本</span>
                    <span className="hidden truncate text-[10.5px] font-normal text-muted-foreground/75 md:inline">
                      每行一个账号，或粘贴 CSV / JSON
                    </span>
                  </label>
                  <motion.span
                    animate={{ scale: 1, opacity: 1 }}
                    className={cn(
                      "inline-flex shrink-0 items-center gap-1 rounded-full px-2.5 py-1 text-[10px] font-semibold tabular-nums transition-colors duration-200",
                      batchStats.count > 0
                        ? "bg-brand/12 text-brand-ink"
                        : "bg-foreground/[0.05] text-muted-foreground"
                    )}
                    initial={
                      shouldReduceMotion ? { scale: 1 } : { scale: 0.9 }
                    }
                    key={batchStats.count}
                    transition={spring.fast}
                  >
                    <Sparkles className="size-3" />
                    {batchStats.count > 0
                      ? `${batchStats.count} 行 · ${batchStats.format}`
                      : "等待输入"}
                  </motion.span>
                </div>

                <textarea
                  aria-describedby="batch-format-hint"
                  className="import-control import-textarea mono"
                  id="batch-raw-text"
                  onChange={(e) => setRawText(e.target.value)}
                  placeholder={
                    "example1@gmail.com----Password123----JBSWY3DPEHPK3PXP\nexample2@gmail.com----Password456"
                  }
                  required
                  rows={5}
                  spellCheck={false}
                  value={rawText}
                />

                <div
                  className="mt-2 flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5"
                  id="batch-format-hint"
                >
                  <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[10px] text-muted-foreground/80">
                    <span className="inline-flex items-center gap-1">
                      <ChevronRight className="size-2.5 text-brand-ink" />
                      空行自动跳过
                    </span>
                    <span className="inline-flex items-center gap-1">
                      <ChevronRight className="size-2.5 text-brand-ink" />
                      当前分隔符{" "}
                      <code className="mono text-[10px] text-foreground/70">
                        {delimiter.trim() || "----"}
                      </code>
                    </span>
                  </div>
                  <AnimatePresence initial={false}>
                    {rawText ? (
                      <motion.button
                        animate={{ opacity: 1, x: 0 }}
                        className="inline-flex cursor-pointer items-center gap-1 rounded-md px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground transition-colors duration-150 hover:bg-foreground/[0.05] hover:text-foreground"
                        exit={{ opacity: 0, x: 4 }}
                        initial={{ opacity: 0, x: 4 }}
                        onClick={() => {
                          setRawText("");
                          setImportErrors([]);
                        }}
                        transition={spring.fast}
                        type="button"
                      >
                        <X className="size-3" />
                        清空文本
                      </motion.button>
                    ) : null}
                  </AnimatePresence>
                </div>
              </div>

              <div className="import-panel rounded-2xl bg-foreground/[0.028] p-3 shadow-[inset_0_1px_0_rgba(255,255,255,0.035)] sm:p-3.5">
                <div className="mb-2.5 flex items-center gap-2">
                  <span className="text-[10.5px] font-semibold tracking-[0.14em] text-muted-foreground/70 uppercase">
                    导入规则
                  </span>
                  <span className="h-px flex-1 bg-gradient-to-r from-brand/25 via-brand/10 to-transparent" />
                </div>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <Field
                    hint="默认 ----"
                    htmlFor="batch-delimiter"
                    label="字段分隔符"
                  >
                    <TextInput
                      className="mono"
                      icon={
                        <span className="mono text-[11px] font-semibold">
                          #
                        </span>
                      }
                      id="batch-delimiter"
                      onChange={(e) => setDelimiter(e.target.value)}
                      spellCheck={false}
                      value={delimiter}
                    />
                  </Field>
                  <Field hint="导入后归属" htmlFor="batch-group" label="归属分组">
                    <SelectInput
                      icon={<FolderOpen className="size-3.5" />}
                      id="batch-group"
                      onChange={(e) => setGroupId(e.target.value)}
                      value={groupId}
                    >
                      <option value="">默认（不分组）</option>
                      {groups.map((group) => (
                        <option key={group.id} value={group.id}>
                          {group.name}
                        </option>
                      ))}
                    </SelectInput>
                  </Field>
                  <Field
                    hint="小时，可留空"
                    htmlFor="batch-recheck"
                    label="复查间隔"
                  >
                    <TextInput
                      icon={<Clock3 className="size-3.5" />}
                      id="batch-recheck"
                      max={720}
                      min={1}
                      onChange={(e) => setRecheckHours(e.target.value)}
                      placeholder="沿用分组 / 全局(24h)"
                      type="number"
                      value={recheckHours}
                    />
                  </Field>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                <ToggleCard
                  checked={autoAssignProxy}
                  description="按代理池容量自动分摊，保持账号出口稳定"
                  icon={<Network className="size-4" />}
                  id="import-auto-proxy"
                  onCheckedChange={setAutoAssignProxy}
                  title="自动分配粘性代理"
                />
                <ToggleCard
                  checked={overwriteExisting}
                  description="重复导入时更新密码、TOTP 与分组信息"
                  icon={<RefreshCw className="size-4" />}
                  id="import-overwrite-existing"
                  onCheckedChange={setOverwriteExisting}
                  title="已存在邮箱覆盖凭据"
                />
              </div>

              <AnimatePresence initial={false}>
                {importErrors.length > 0 && (
                  <motion.div
                    animate={{ height: "auto", opacity: 1 }}
                    className="overflow-hidden"
                    exit={{ height: 0, opacity: 0 }}
                    initial={{ height: 0, opacity: 0 }}
                    transition={spring.moderate}
                  >
                    <div className="rounded-2xl bg-amber-500/[0.08] p-3 shadow-[inset_0_0_0_1px_color-mix(in_oklab,var(--color-amber)_24%,transparent)]">
                      <div className="mb-1.5 flex items-center gap-2 text-[11.5px] font-semibold text-amber-ink">
                        <AlertCircle className="size-3.5" />
                        异常行明细
                        <span className="rounded-full bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-medium">
                          {importErrors.length}
                        </span>
                      </div>
                      <div className="max-h-28 space-y-1 overflow-y-auto pr-1 text-[11px] leading-relaxed">
                        {importErrors.map((error, index) => (
                          <div
                            className="flex items-start gap-2 text-amber-ink/85"
                            key={index}
                          >
                            <span className="mono shrink-0 rounded-md bg-amber-500/10 px-1.5 py-px text-[10px]">
                              第 {String(error.line ?? "?")} 行
                            </span>
                            <span className="min-w-0 break-words">
                              {String(error.error ?? "解析失败")}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
            </motion.form>
          )}

          {tab === "single" && (
            <motion.form
              animate={{ filter: "blur(0px)", opacity: 1, scale: 1, y: 0 }}
              className="space-y-3"
              exit={{ filter: "blur(4px)", opacity: 0, scale: 0.99, y: -8 }}
              id={FORM_ID.single}
              initial={
                shouldReduceMotion
                  ? { opacity: 0 }
                  : {
                      filter: "blur(6px)",
                      opacity: 0,
                      scale: 0.985,
                      y: 12,
                    }
              }
              key="single"
              onSubmit={handleSingleSubmit}
              transition={shouldReduceMotion ? { duration: 0 } : spring.moderate}
            >
              <div className="import-panel rounded-2xl bg-foreground/[0.028] p-3 shadow-[inset_0_1px_0_rgba(255,255,255,0.035)] sm:p-4">
                <div className="mb-3 flex items-center gap-2">
                  <span className="grid size-6 place-items-center rounded-lg bg-brand/10 text-brand-ink">
                    <Mail className="size-3.5" />
                  </span>
                  <span className="text-[11.5px] font-semibold tracking-[0.02em] text-foreground/85">
                    Google 登录凭据
                  </span>
                  <span className="h-px flex-1 bg-gradient-to-r from-brand/20 to-transparent" />
                </div>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <Field htmlFor="single-email" label="Google 邮箱" required>
                    <TextInput
                      autoComplete="off"
                      icon={<Mail className="size-3.5" />}
                      id="single-email"
                      onChange={(e) => setEmail(e.target.value)}
                      placeholder="name@gmail.com"
                      required
                      type="email"
                      value={email}
                    />
                  </Field>
                  <Field htmlFor="single-password" label="密码" required>
                    <TextInput
                      autoComplete="new-password"
                      icon={<Lock className="size-3.5" />}
                      id="single-password"
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="输入账号密码"
                      required
                      type="password"
                      value={password}
                    />
                  </Field>
                </div>
                <Field
                  className="mt-3"
                  hint="Base32 · 本地计算 6 位码"
                  htmlFor="single-totp"
                  label="2FA Authenticator TOTP Secret（可选）"
                >
                  <TextInput
                    autoComplete="off"
                    className="mono"
                    icon={<KeyRound className="size-3.5" />}
                    id="single-totp"
                    onChange={(e) => setTotpSecret(e.target.value)}
                    placeholder="例如 JBSWY3DPEHPK3PXP（平台本地实时计算）"
                    spellCheck={false}
                    value={totpSecret}
                  />
                </Field>
              </div>

              <div className="import-panel rounded-2xl bg-foreground/[0.028] p-3 shadow-[inset_0_1px_0_rgba(255,255,255,0.035)] sm:p-4">
                <div className="mb-3 flex items-center gap-2">
                  <span className="grid size-6 place-items-center rounded-lg bg-brand/10 text-brand-ink">
                    <Network className="size-3.5" />
                  </span>
                  <span className="text-[11.5px] font-semibold tracking-[0.02em] text-foreground/85">
                    网络与归属
                  </span>
                  <span className="h-px flex-1 bg-gradient-to-r from-brand/20 to-transparent" />
                </div>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <Field htmlFor="single-proxy" label="绑定代理池节点">
                    <SelectInput
                      icon={<Network className="size-3.5" />}
                      id="single-proxy"
                      onChange={(e) => setProxyId(e.target.value)}
                      value={proxyId}
                    >
                      <option value="">
                        不绑定（使用服务器出口或全局代理）
                      </option>
                      {proxies.map((proxy) => (
                        <option key={proxy.id} value={proxy.id}>
                          {proxy.name} ({proxy.bound_accounts}/
                          {proxy.max_accounts})
                        </option>
                      ))}
                    </SelectInput>
                  </Field>
                  <Field htmlFor="single-custom-proxy" label="或填写专属代理 URL">
                    <TextInput
                      className="mono"
                      icon={<Globe className="size-3.5" />}
                      id="single-custom-proxy"
                      onChange={(e) => setCustomProxy(e.target.value)}
                      placeholder="http://user:pass@ip:port 或 socks5://..."
                      spellCheck={false}
                      value={customProxy}
                    />
                  </Field>
                  <Field htmlFor="single-group" label="归属分组">
                    <SelectInput
                      icon={<FolderOpen className="size-3.5" />}
                      id="single-group"
                      onChange={(e) => setGroupId(e.target.value)}
                      value={groupId}
                    >
                      <option value="">默认（不分组）</option>
                      {groups.map((group) => (
                        <option key={group.id} value={group.id}>
                          {group.name}
                        </option>
                      ))}
                    </SelectInput>
                  </Field>
                  <Field hint="仅本地备注" htmlFor="single-notes" label="备注">
                    <TextInput
                      icon={<FileText className="size-3.5" />}
                      id="single-notes"
                      onChange={(e) => setNotes(e.target.value)}
                      placeholder="例如：备用账号 / 客户 A"
                      value={notes}
                    />
                  </Field>
                </div>
              </div>

              <div className="flex items-center gap-2 rounded-xl bg-brand/[0.055] px-3 py-2 text-[10.5px] leading-relaxed text-muted-foreground">
                <ShieldCheck className="size-3.5 shrink-0 text-brand-ink" />
                账号创建后默认进入探测流程；探测为封禁状态时再显示申诉相关操作。
              </div>
            </motion.form>
          )}

          {tab === "totp" && (
            <motion.form
              animate={{ filter: "blur(0px)", opacity: 1, scale: 1, y: 0 }}
              className="space-y-3"
              exit={{ filter: "blur(4px)", opacity: 0, scale: 0.99, y: -8 }}
              id={FORM_ID.totp}
              initial={
                shouldReduceMotion
                  ? { opacity: 0 }
                  : {
                      filter: "blur(6px)",
                      opacity: 0,
                      scale: 0.985,
                      y: 12,
                    }
              }
              key="totp"
              onSubmit={handleCalcTotp}
              transition={shouldReduceMotion ? { duration: 0 } : spring.moderate}
            >
              <div className="import-panel rounded-2xl bg-foreground/[0.028] p-3 shadow-[inset_0_1px_0_rgba(255,255,255,0.035)] sm:p-4">
                <Field
                  hint="RFC 6238 · Base32"
                  htmlFor="totp-calc-secret"
                  label="Authenticator TOTP Secret"
                >
                  <div className="flex items-center gap-2">
                    <TextInput
                      autoComplete="off"
                      className="mono min-w-0 flex-1"
                      icon={<KeyRound className="size-3.5" />}
                      id="totp-calc-secret"
                      onChange={(e) => {
                        setCalcSecret(e.target.value);
                        setCalcStarted(false);
                        setMessage(null);
                      }}
                      placeholder="粘贴 Base32 密钥，例如 JBSWY3DPEHPK3PXP"
                      spellCheck={false}
                      value={calcSecret}
                    />
                    {calcSecret ? (
                      <SmoothButton
                        className="h-10 shrink-0 rounded-xl px-3 text-[11.5px]"
                        color="neutral"
                        onClick={() => {
                          setCalcSecret("");
                          setCalcStarted(false);
                          setMessage(null);
                        }}
                        prefix={<X className="size-3.5" />}
                        size="default"
                        type="button"
                        variant="soft"
                      >
                        清空
                      </SmoothButton>
                    ) : null}
                  </div>
                </Field>
                <p className="mt-2.5 flex items-start gap-2 text-[10.5px] leading-relaxed text-muted-foreground/80">
                  <ShieldCheck className="mt-px size-3.5 shrink-0 text-brand-ink" />
                  与 2fa.vip 一致的标准算法：30 秒周期、6 位动态码。密钥只发送到本地后端计算，不外发第三方。
                </p>
              </div>

              <AnimatePresence initial={false} mode="wait">
                {calcResult ? (
                  <motion.div
                    animate={{ opacity: 1, scale: 1, y: 0 }}
                    exit={{ opacity: 0, scale: 0.985, y: -6 }}
                    initial={
                      shouldReduceMotion
                        ? { opacity: 1 }
                        : { opacity: 0, scale: 0.97, y: 10 }
                    }
                    key={`result-${calcResult.code}`}
                    transition={
                      shouldReduceMotion ? { duration: 0 } : spring.slow
                    }
                  >
                    <BorderBeam
                      className="import-totp-result relative overflow-hidden rounded-2xl bg-gradient-to-br from-brand/[0.085] via-card/70 to-brand-secondary/[0.075] p-4 sm:p-5"
                      colorFrom="#6366f1"
                      colorTo="#a855f7"
                      duration={5}
                      radius={18}
                    >
                      <div
                        aria-hidden="true"
                        className="pointer-events-none absolute -top-14 left-1/2 h-28 w-64 -translate-x-1/2 rounded-full bg-brand/20 blur-3xl"
                      />
                      <div className="relative">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="inline-flex items-center gap-1.5 text-[11px] font-medium text-brand-ink">
                            <span className="relative flex size-1.5">
                              <span
                                className={cn(
                                  "absolute inline-flex size-full rounded-full opacity-60 motion-reduce:hidden",
                                  liveRemaining > 0 && !calcLive.error
                                    ? "animate-ping bg-emerald-500"
                                    : calcLive.error
                                      ? "bg-rose-500"
                                      : "animate-ping bg-brand"
                                )}
                              />
                              <span
                                className={cn(
                                  "relative inline-flex size-1.5 rounded-full",
                                  liveRemaining > 0 && !calcLive.error
                                    ? "bg-emerald-500"
                                    : calcLive.error
                                      ? "bg-rose-500"
                                      : "bg-brand"
                                )}
                              />
                            </span>
                            {calcLive.error
                              ? calcLive.retrying
                                ? "动态码自动刷新失败，重试中…"
                                : "动态码自动刷新失败"
                              : calcLive.syncing && liveRemaining <= 0
                                ? "正在自动刷新动态码…"
                                : "当前 6 位动态验证码"}
                          </span>
                          <span className="inline-flex items-center gap-1 rounded-full bg-brand/10 px-2 py-0.5 text-[10px] font-medium text-brand-ink">
                            <ShieldCheck className="size-3" />
                            仅本地计算
                          </span>
                        </div>

                        <div className="mt-3.5 flex flex-wrap items-center justify-between gap-3">
                          <div
                            aria-label={`动态验证码 ${calcResult.code}`}
                            className="flex items-center gap-1.5 sm:gap-2"
                          >
                            {calcResult.code.split("").map((digit, index) => (
                              <Fragment key={`${calcResult.code}-${index}`}>
                                <motion.span
                                  animate={{ opacity: 1, rotateX: 0 }}
                                  className={cn(
                                    "grid size-9 place-items-center rounded-xl bg-card/90 font-mono text-[21px] font-bold text-foreground shadow-[0_10px_24px_-14px_var(--color-brand),inset_0_0_0_1px_color-mix(in_oklab,var(--color-brand)_20%,transparent)] transition-opacity duration-200 sm:size-11 sm:text-[24px]",
                                    index === 2 && "mr-0.5 sm:mr-1.5",
                                    (liveRemaining <= 0 || calcLive.error) &&
                                      "opacity-40"
                                  )}
                                  initial={
                                    shouldReduceMotion
                                      ? { opacity: 1 }
                                      : { opacity: 0, rotateX: -65 }
                                  }
                                  transition={{
                                    delay: shouldReduceMotion
                                      ? 0
                                      : index * 0.035,
                                    duration: shouldReduceMotion ? 0 : 0.32,
                                    ease: "easeOut",
                                  }}
                                >
                                  {digit}
                                </motion.span>
                              </Fragment>
                            ))}
                          </div>
                          <ButtonCopy
                            aria-label="复制 6 位动态码"
                            className="size-10 rounded-xl bg-card/85 text-foreground shadow-[0_10px_24px_-16px_var(--color-brand),inset_0_0_0_1px_color-mix(in_oklab,var(--color-brand)_18%,transparent)] transition-[transform,background-color,color] duration-200 hover:-translate-y-0.5 hover:bg-brand hover:text-on-brand"
                            text={calcResult.code}
                          />
                        </div>

                        <div className="mt-4 flex items-center gap-3">
                          <div className="h-1.5 min-w-0 flex-1 overflow-hidden rounded-full bg-foreground/[0.07]">
                            <motion.div
                              animate={{
                                width: `${Math.max(
                                  0,
                                  Math.min(
                                    100,
                                    (liveRemaining /
                                      (calcResult.interval || 30)) *
                                      100
                                  )
                                )}%`,
                              }}
                              className="h-full rounded-full bg-gradient-to-r from-brand to-brand-secondary"
                              transition={{
                                duration: shouldReduceMotion ? 0 : 0.35,
                                ease: "easeOut",
                              }}
                            />
                          </div>
                          <span
                            className={cn(
                              "inline-flex shrink-0 items-center gap-1 text-[10.5px] font-medium tabular-nums",
                              calcLive.error
                                ? "text-rose-500"
                                : liveRemaining <= 0
                                  ? "text-brand-ink"
                                  : "text-muted-foreground"
                            )}
                          >
                            <RefreshCw
                              className={cn(
                                "size-3.5",
                                calcLive.syncing &&
                                  !shouldReduceMotion &&
                                  "animate-spin"
                              )}
                            />
                            {calcLive.syncing
                              ? "自动刷新中…"
                              : calcLive.error
                                ? calcLive.retrying
                                  ? "自动重试中…"
                                  : "刷新失败"
                                : `${liveRemaining}s 后自动刷新`}
                          </span>
                        </div>
                        {calcLive.error && (
                          <div className="mt-2.5 flex items-start gap-1.5 text-[10.5px] leading-relaxed text-rose-600 dark:text-rose-400">
                            <AlertCircle className="mt-px size-3.5 shrink-0" />
                            <span className="min-w-0 break-words">
                              自动刷新异常：{calcLive.error}
                              {calcLive.retrying ? "（正在自动重试）" : ""}
                            </span>
                          </div>
                        )}
                      </div>
                    </BorderBeam>
                  </motion.div>
                ) : (
                  <motion.div
                    animate={{ opacity: 1, scale: 1, y: 0 }}
                    className="import-totp-empty relative grid place-items-center overflow-hidden rounded-2xl bg-foreground/[0.022] px-4 py-6 text-center"
                    exit={{ opacity: 0, scale: 0.985, y: -4 }}
                    initial={{ opacity: 0, scale: 0.985, y: 8 }}
                    key="totp-empty"
                    transition={
                      shouldReduceMotion ? { duration: 0 } : spring.moderate
                    }
                  >
                    <div
                      aria-hidden="true"
                      className="pointer-events-none absolute inset-x-12 top-0 h-px bg-gradient-to-r from-transparent via-brand/35 to-transparent"
                    />
                    <div className="relative">
                      <motion.div
                        animate={
                          shouldReduceMotion
                            ? undefined
                            : { y: [0, -4, 0], rotate: [0, -4, 0, 4, 0] }
                        }
                        className="mx-auto grid size-11 place-items-center rounded-2xl bg-gradient-to-br from-brand/15 to-brand-secondary/10 text-brand-ink shadow-[inset_0_0_0_1px_color-mix(in_oklab,var(--color-brand)_18%,transparent)]"
                        transition={{
                          duration: 3.8,
                          ease: "easeInOut",
                          repeat: Infinity,
                        }}
                      >
                        <KeyRound className="size-5" />
                      </motion.div>
                      <div
                        aria-hidden="true"
                        className="mt-4 flex items-center justify-center gap-1.5"
                      >
                        {Array.from({ length: 6 }).map((_, index) => (
                          <motion.span
                            animate={
                              shouldReduceMotion
                                ? { opacity: 0.35 }
                                : { opacity: [0.22, 0.55, 0.22], y: [0, -3, 0] }
                            }
                            className={cn(
                              "grid size-7 place-items-center rounded-lg bg-foreground/[0.035] font-mono text-[14px] font-semibold text-muted-foreground/50 sm:size-8",
                              index === 2 && "mr-1"
                            )}
                            key={index}
                            transition={{
                              delay: index * 0.12,
                              duration: 2.8,
                              ease: "easeInOut",
                              repeat: Infinity,
                            }}
                          >
                            0
                          </motion.span>
                        ))}
                      </div>
                      <p className="mt-4 text-[12.5px] font-medium text-foreground/85">
                        输入 Secret 后点击下方「计算 6 位码」
                      </p>
                      <p className="mt-1 text-[10.5px] text-muted-foreground/80">
                        每 30 秒自动轮换，无需联网或打开第三方网站
                      </p>
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
            </motion.form>
          )}
        </AnimatePresence>
      </div>

      <div className="relative z-10 flex shrink-0 flex-col gap-2.5 bg-card/30 px-5 py-3.5 backdrop-blur-xl sm:flex-row sm:items-center sm:justify-between sm:px-8">
        <div className="pointer-events-none absolute inset-x-5 top-0 h-px bg-gradient-to-r from-transparent via-brand/25 to-transparent sm:inset-x-8" />
        <div className="flex min-w-0 items-center gap-2 text-[10.5px] text-muted-foreground/85">
          <span className="grid size-6 shrink-0 place-items-center rounded-full bg-brand/10 text-brand-ink">
            <ShieldCheck className="size-3.5" />
          </span>
          <AnimatePresence initial={false} mode="wait">
            <motion.span
              animate={{ opacity: 1, y: 0 }}
              className="truncate"
              exit={{ opacity: 0, y: -4 }}
              initial={{ opacity: 0, y: 4 }}
              key={footerHint}
              transition={spring.fast}
            >
              {footerHint}
            </motion.span>
          </AnimatePresence>
        </div>

        <div className="flex shrink-0 items-center justify-end gap-2">
          <SmoothButton
            className="h-10 rounded-xl px-4 text-[12px] text-muted-foreground hover:bg-foreground/[0.05] hover:text-foreground"
            color="neutral"
            onClick={onClose}
            size="default"
            type="button"
            variant="ghost"
          >
            关闭
          </SmoothButton>
          <SmoothButton
            className="min-w-[150px] rounded-xl px-5 text-[12.5px] font-semibold"
            color="accent"
            form={activeFormId}
            loading={
              tab === "totp" ? calcLive.syncing && !calcResult : submitting
            }
            prefix={
              tab === "totp" ? (
                <KeyRound className="size-4" />
              ) : (
                <Sparkles className="size-4" />
              )
            }
            size="default"
            suffix={
              <ArrowRight className="size-4 transition-transform duration-300 group-hover/button:translate-x-0.5" />
            }
            type="submit"
            variant="candy"
          >
            {PRIMARY_LABEL[tab]}
          </SmoothButton>
        </div>
      </div>
    </Dialog>
  );
};
