import React, { useCallback, useEffect, useMemo, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import {
  Activity,
  AlertTriangle,
  Camera,
  Clock3,
  Download,
  FolderOpen,
  Globe,
  History,
  Image as ImageIcon,
  LogOut,
  MonitorPlay,
  Play,
  RefreshCw,
  Search,
  Settings,
  ShieldCheck,
  Trash2,
  Upload,
  Users,
  X,
} from "lucide-react";
import { api } from "./api/client";
import { AccountDetailDrawer } from "./components/AccountDetailDrawer";
import { ImportModal } from "./components/ImportModal";
import { NoVncModal } from "./components/NoVncModal";
import { OperationResultDialog } from "./components/OperationResultDialog";
import {
  AppealStateBadge,
  OfficialStateBadge,
  TaskStatusBadge,
  formatDateTime,
} from "./components/StatusBadge";
import Badge, { StatusDot } from "./components/smoothui/badge";
import BorderBeam from "./components/smoothui/border-beam";
import CountBadge from "./components/smoothui/count-badge";
import PriceFlow from "./components/smoothui/price-flow";
import SmoothButton from "./components/smoothui/smooth-button";
import {
  TabsIndicator,
  TabsList,
  TabsRoot,
  TabsTab,
} from "./components/smoothui/tabs";
import { toast } from "./components/smoothui/toast";
import { PixelToggle } from "./components/pixel-toggle/PixelToggle";
import { LiquidCallCta } from "./components/liquid-call-cta/LiquidCallCta";
import { ProxiesAndGroupsPage } from "./pages/ProxiesAndGroupsPage";
import { SettingsPage } from "./pages/SettingsPage";
import { CollapsibleBanner } from "./components/interior/collapsible-banner";
import {
  CommandPalette,
  type CommandItem,
} from "./components/interior/command-palette";
import { Dropdown } from "./components/interior/dropdown";
import { HoldToConfirm } from "./components/interior/hold-to-confirm";
import { Lightbox } from "./components/interior/lightbox";
import { Pagination } from "./components/interior/pagination";
import { canAppeal, primaryActionFor } from "./lib/account-state";
import type { OperationAction, OperationItem } from "./lib/operations";
import { useOperationRunner } from "./hooks/useOperationRunner";
import type {
  AccountGroup,
  AccountItem,
  CheckRun,
  DashboardSummary,
  ProxyEndpoint,
  ScreenshotItem,
  TakeoverSession,
} from "./types";

type NavTab = "accounts" | "takeovers" | "proxies" | "evidence" | "settings";
type ThemeMode = "light" | "dark" | "system";
type StatTone = "brand" | "green" | "blue" | "amber" | "destructive";

const NAV_TABS: NavTab[] = [
  "accounts",
  "takeovers",
  "proxies",
  "evidence",
  "settings",
];

const PAGE_TRANSITION = {
  duration: 0.22,
  ease: [0.23, 1, 0.32, 1] as const,
};

const TONE_STYLES: Record<
  StatTone,
  { icon: string; glow: string; value: string }
> = {
  brand: {
    icon: "bg-brand/10 text-brand-ink ring-brand/15",
    glow: "from-brand/12",
    value: "text-foreground",
  },
  green: {
    icon: "bg-green/12 text-green-ink ring-green/15",
    glow: "from-green/12",
    value: "text-green-ink",
  },
  blue: {
    icon: "bg-blue/12 text-blue-ink ring-blue/15",
    glow: "from-blue/12",
    value: "text-blue-ink",
  },
  amber: {
    icon: "bg-amber/15 text-amber-ink ring-amber/20",
    glow: "from-amber/14",
    value: "text-amber-ink",
  },
  destructive: {
    icon: "bg-destructive/10 text-destructive-ink ring-destructive/15",
    glow: "from-destructive/12",
    value: "text-destructive-ink",
  },
};

function getStoredTheme(): ThemeMode {
  if (typeof window === "undefined") return "light";
  const stored = window.localStorage.getItem("ag-theme");
  return stored === "light" || stored === "dark" || stored === "system"
    ? stored
    : "light";
}

function getInitialTab(): NavTab {
  if (typeof window === "undefined") return "accounts";
  const requested = new URLSearchParams(window.location.search).get("tab");
  return NAV_TABS.includes(requested as NavTab)
    ? (requested as NavTab)
    : "accounts";
}

function shouldOpenImport(): boolean {
  if (typeof window === "undefined") return false;
  return new URLSearchParams(window.location.search).get("import") === "1";
}

export default function App({
  onHome,
  onLogout,
  username,
}: {
  onHome?: () => void;
  onLogout?: () => void | Promise<void>;
  username?: string | null;
}) {
  const [tab, setTab] = useState<NavTab>(getInitialTab);
  const [theme, setTheme] = useState<ThemeMode>(getStoredTheme);
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [chromeReady, setChromeReady] = useState<boolean | null>(null);

  // Accounts table state
  const [accounts, setAccounts] = useState<AccountItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [stateFilter, setStateFilter] = useState("");
  const [appealFilter, setAppealFilter] = useState("");
  const [groupFilter, setGroupFilter] = useState("");
  const [selectedIds, setSelectedIds] = useState<number[]>([]);

  // Supporting collections
  const [groups, setGroups] = useState<AccountGroup[]>([]);
  const [proxies, setProxies] = useState<ProxyEndpoint[]>([]);
  const [takeovers, setTakeovers] = useState<TakeoverSession[]>([]);
  const [runs, setRuns] = useState<CheckRun[]>([]);
  const [screenshots, setScreenshots] = useState<ScreenshotItem[]>([]);

  // Modals / Drawers
  const [importOpen, setImportOpen] = useState(shouldOpenImport);
  const [detailAccountId, setDetailAccountId] = useState<number | null>(null);
  const [activeTakeover, setActiveTakeover] =
    useState<TakeoverSession | null>(null);
  const [previewImg, setPreviewImg] = useState<string | null>(null);
  const [paletteOpen, setPaletteOpen] = useState(false);

  useEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const applyTheme = () => {
      const dark =
        theme === "dark" || (theme === "system" && media.matches);
      document.documentElement.classList.toggle("dark", dark);
      document.documentElement.style.colorScheme = dark ? "dark" : "light";
    };
    applyTheme();
    window.localStorage.setItem("ag-theme", theme);
    if (theme !== "system") return;
    media.addEventListener("change", applyTheme);
    return () => media.removeEventListener("change", applyTheme);
  }, [theme]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPaletteOpen((open) => !open);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const refreshAll = useCallback(async () => {
    try {
      const [sum, accRes, grpRes, prxRes, tkRes] = await Promise.all([
        api.getSummary(),
        api.listAccounts({
          q: search || undefined,
          official_state: stateFilter || undefined,
          appeal_state: appealFilter || undefined,
          group_id: groupFilter ? Number(groupFilter) : undefined,
          page,
          page_size: 50,
        }),
        api.listGroups(),
        api.listProxies(),
        api.listTakeovers(false),
      ]);
      setSummary(sum);
      setAccounts(accRes.items);
      setTotal(accRes.total);
      setGroups(grpRes);
      setProxies(prxRes);
      setTakeovers(tkRes);
      if (tab === "evidence") {
        const [rList, sList] = await Promise.all([
          api.listRuns(60),
          api.listScreenshots(60),
        ]);
        setRuns(rList);
        setScreenshots(sList);
      }
    } catch (err) {
      console.error(err);
    }
  }, [search, stateFilter, appealFilter, groupFilter, page, tab]);

  useEffect(() => {
    api
      .getHealth()
      .then((h) => setChromeReady(h.chrome_detected))
      .catch(() => setChromeReady(false));
  }, []);

  useEffect(() => {
    void refreshAll();
    const timer = window.setInterval(() => {
      void refreshAll();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [refreshAll]);

  const waitingTakeovers = takeovers.filter(
    (t) => t.status === "WAITING" || t.status === "IN_PROGRESS"
  );
  const activeFilterCount = [search, stateFilter, appealFilter, groupFilter].filter(
    Boolean
  ).length;

  const clearFilters = () => {
    setSearch("");
    setStateFilter("");
    setAppealFilter("");
    setGroupFilter("");
    setPage(1);
  };

  const toggleSelectAll = () => {
    if (selectedIds.length === accounts.length) {
      setSelectedIds([]);
    } else {
      setSelectedIds(accounts.map((a) => a.id));
    }
  };

  const toggleSelect = (id: number) => {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  };

  const { operation, runOperation, closeOperation, hasPending } =
    useOperationRunner(refreshAll);

  const runBatchAction = async (
    action: OperationAction,
    ids?: number[]
  ) => {
    const targetIds = ids ?? selectedIds;
    if (targetIds.length === 0) return;
    const emails = new Map(accounts.map((account) => [account.id, account.email]));
    setSelectedIds([]);
    await runOperation({
      action,
      targets: targetIds.map((accountId) => ({
        accountId,
        email: emails.get(accountId),
      })),
    });
  };

  const runAllAccounts = async () => {
    setSelectedIds([]);
    await runOperation({
      action: "check_and_appeal",
      targets: [],
      scope: "all",
    });
  };

  const handleOpenAccountFromOperation = (accountId: number) => {
    closeOperation();
    setDetailAccountId(accountId);
  };

  const handleOpenTakeoverFromOperation = (item: OperationItem) => {
    closeOperation();
    void (async () => {
      const findActive = (rows: TakeoverSession[]) =>
        rows.find(
          (session) =>
            (item.takeoverId !== null && session.id === item.takeoverId) ||
            (session.account_id === item.accountId &&
              (session.status === "WAITING" || session.status === "IN_PROGRESS"))
        );
      let session = findActive(takeovers);
      if (!session) {
        try {
          session = findActive(await api.listTakeovers(true));
        } catch {
          session = undefined;
        }
      }
      if (session) {
        setActiveTakeover(session);
      } else {
        toast.info("人工接管会话尚未就绪，请稍候重试");
      }
    })();
  };

  const handleDeleteAccount = async (id: number, email: string) => {
    try {
      await api.deleteAccount(id);
      toast.success("账号已删除", { description: email });
      await refreshAll();
    } catch (err) {
      toast.error("删除失败", {
        description: err instanceof Error ? err.message : "请稍后重试",
      });
    }
  };

  const handleDeleteScreenshot = async (shot: ScreenshotItem) => {
    try {
      await api.deleteScreenshot(shot.id);
      setScreenshots((prev) => prev.filter((item) => item.id !== shot.id));
      toast.success("截图已删除", {
        description: shot.account_email || shot.event_type,
      });
      await refreshAll();
    } catch (err) {
      toast.error("删除截图失败", {
        description: err instanceof Error ? err.message : "请稍后重试",
      });
    }
  };

  const handleClearScreenshots = async () => {
    try {
      const res = await api.clearScreenshots({});
      setScreenshots([]);
      toast.success(`已清理 ${res.deleted} 张截图`, {
        description: res.files_removed ? `同步移除 ${res.files_removed} 个文件` : undefined,
      });
      await refreshAll();
    } catch (err) {
      toast.error("清理截图失败", {
        description: err instanceof Error ? err.message : "请稍后重试",
      });
    }
  };

  const handleDeleteRun = async (run: CheckRun) => {
    try {
      await api.deleteRun(run.id);
      setRuns((prev) => prev.filter((item) => item.id !== run.id));
      toast.success("执行流水已删除", {
        description: run.account_email || `#${run.account_id}`,
      });
      await refreshAll();
    } catch (err) {
      toast.error("删除流水失败", {
        description: err instanceof Error ? err.message : "请稍后重试",
      });
    }
  };

  const handleClearRuns = async () => {
    try {
      const res = await api.clearRuns({});
      setRuns((prev) => prev.filter((r) => r.status === "RUNNING" || r.status === "WAITING_CAPTCHA"));
      toast.success(`已清理 ${res.deleted} 条执行流水`);
      await refreshAll();
    } catch (err) {
      toast.error("清理流水失败", {
        description: err instanceof Error ? err.message : "请稍后重试",
      });
    }
  };

  const handleDeleteTakeover = async (tk: TakeoverSession) => {
    try {
      await api.deleteTakeover(tk.id);
      setTakeovers((prev) => prev.filter((item) => item.id !== tk.id));
      toast.success("接管记录已删除", {
        description: tk.account_email || `账号 #${tk.account_id}`,
      });
      await refreshAll();
    } catch (err) {
      toast.error("删除接管记录失败", {
        description: err instanceof Error ? err.message : "请稍后重试",
      });
    }
  };

  const handleClearTakeovers = async () => {
    try {
      const res = await api.clearTakeovers({});
      toast.success(`已清理 ${res.deleted} 条历史接管记录`);
      await refreshAll();
    } catch (err) {
      toast.error("清理接管记录失败", {
        description: err instanceof Error ? err.message : "请稍后重试",
      });
    }
  };

  const navItems: Array<{
    id: NavTab;
    label: string;
    mobileLabel: string;
    icon: React.ReactNode;
    badge?: number;
  }> = [
    {
      id: "accounts",
      label: "账号验活",
      mobileLabel: "账号",
      icon: <Users className="size-3.5" />,
    },
    {
      id: "takeovers",
      label: "人工接管",
      mobileLabel: "接管",
      icon: <MonitorPlay className="size-3.5" />,
      badge: waitingTakeovers.length,
    },
    {
      id: "proxies",
      label: "代理分组",
      mobileLabel: "代理",
      icon: <Globe className="size-3.5" />,
    },
    {
      id: "evidence",
      label: "日志留证",
      mobileLabel: "留证",
      icon: <Camera className="size-3.5" />,
    },
    {
      id: "settings",
      label: "调度配置",
      mobileLabel: "配置",
      icon: <Settings className="size-3.5" />,
    },
  ];

  const commandItems: CommandItem[] = [
    {
      id: "tab:accounts",
      label: "账号验活与申诉队列",
      hint: "查看账号、状态与任务",
      keywords: "accounts 账号 验活 申诉 队列",
      shortcut: ["G", "A"],
    },
    {
      id: "tab:takeovers",
      label: "人工验证接管中心",
      hint: waitingTakeovers.length
        ? `${waitingTakeovers.length} 个等待处理`
        : "noVNC 接管队列",
      keywords: "takeover novnc captcha 接管 人工验证",
      shortcut: ["G", "T"],
    },
    {
      id: "tab:proxies",
      label: "代理与分组",
      hint: "出口隔离、负载与策略",
      keywords: "proxies groups proxy 代理 分组",
      shortcut: ["G", "P"],
    },
    {
      id: "tab:evidence",
      label: "日志与截图留证",
      hint: "执行流水与证据截图",
      keywords: "evidence logs screenshots 日志 留证 截图",
      shortcut: ["G", "E"],
    },
    {
      id: "tab:settings",
      label: "全局调度配置",
      hint: "复查间隔、并发与 noVNC",
      keywords: "settings config 配置 调度",
      shortcut: ["G", "S"],
    },
    {
      id: "action:import",
      label: "导入账号",
      hint: "批量或单个添加账号",
      keywords: "import upload add 导入 添加",
      shortcut: ["I"],
    },
    {
      id: "action:refresh",
      label: "立即刷新运行态",
      hint: "重新拉取当前面板数据",
      keywords: "refresh reload 刷新",
      shortcut: ["R"],
    },
    {
      id: "action:theme",
      label: "切换浅色 / 深色主题",
      hint: "仅在本机浏览器生效",
      keywords: "theme dark light 主题 深色 浅色",
    },
    {
      id: "action:export",
      label: "导出账号 CSV",
      hint: "下载当前全量账号列表",
      keywords: "export csv download 导出 下载",
    },
    ...(waitingTakeovers.length > 0
      ? [
          {
            id: "action:takeover",
            label: "立即接管最早的人机验证",
            hint: "打开 noVNC 会话",
            keywords: "captcha novnc 接管 验证码 人工",
            shortcut: ["C"],
          },
        ]
      : []),
  ];

  const runCommand = (id: string) => {
    setPaletteOpen(false);
    if (id.startsWith("tab:")) {
      setTab(id.slice(4) as NavTab);
      return;
    }
    switch (id) {
      case "action:import":
        setImportOpen(true);
        break;
      case "action:refresh":
        void refreshAll();
        toast.info("已触发一次手动刷新");
        break;
      case "action:theme":
        setTheme((current) => (current === "dark" ? "light" : "dark"));
        break;
      case "action:export":
        window.location.href = "/api/accounts/export";
        break;
      case "action:takeover":
        if (waitingTakeovers[0]) setActiveTakeover(waitingTakeovers[0]);
        break;
    }
  };

  const handleCommandSelect = (item: CommandItem) => runCommand(item.id);

  useEffect(() => {
    let pendingG = false;
    let chordTimer: number | undefined;

    const onShortcut = (event: KeyboardEvent) => {
      if (
        event.defaultPrevented ||
        event.metaKey ||
        event.ctrlKey ||
        event.altKey ||
        event.repeat ||
        paletteOpen ||
        importOpen ||
        detailAccountId !== null ||
        activeTakeover !== null ||
        operation !== null ||
        previewImg !== null
      ) {
        return;
      }
      const target = event.target;
      if (
        target instanceof HTMLElement &&
        target.closest('input, textarea, select, [contenteditable="true"]')
      ) {
        return;
      }

      const key = event.key.toLowerCase();
      if (pendingG) {
        pendingG = false;
        window.clearTimeout(chordTimer);
        const targetTab = {
          a: "tab:accounts",
          t: "tab:takeovers",
          p: "tab:proxies",
          e: "tab:evidence",
          s: "tab:settings",
        }[key];
        if (targetTab) {
          event.preventDefault();
          runCommand(targetTab);
        }
        return;
      }
      if (key === "g") {
        pendingG = true;
        chordTimer = window.setTimeout(() => {
          pendingG = false;
        }, 900);
        return;
      }

      const directAction = {
        i: "action:import",
        r: "action:refresh",
        c: "action:takeover",
      }[key];
      if (directAction) {
        event.preventDefault();
        runCommand(directAction);
      }
    };

    window.addEventListener("keydown", onShortcut);
    return () => {
      window.removeEventListener("keydown", onShortcut);
      window.clearTimeout(chordTimer);
    };
  }, [
    activeTakeover,
    detailAccountId,
    importOpen,
    operation,
    paletteOpen,
    previewImg,
    runCommand,
  ]);

  const handlePixelThemeChange = useCallback((checked: boolean) => {
    // PixelToggle 的 checked（Day mode）为 true 时是日间主题
    setTheme(checked ? "light" : "dark");
  }, []);

  const handleLiquidImport = useCallback(() => {
    setImportOpen(true);
  }, []);

  const liquidImportOptions = useMemo(
    () => ({
      label: "导入账号",
      height: 112,
      iconButtons: false,
      onAction: handleLiquidImport,
    }),
    [handleLiquidImport],
  );

  const pixelThemeOptions = useMemo(
    () => ({
      checked: theme !== "dark",
      sound: true,
      onCheckedChange: handlePixelThemeChange,
    }),
    [theme, handlePixelThemeChange],
  );

  return (
    <TabsRoot
      className="app-canvas min-h-screen"
      onValueChange={(value) => {
        if (value) setTab(value as NavTab);
      }}
      value={tab}
    >
      <header className="sticky top-0 z-40 overflow-x-clip border-b border-border/70 bg-background/78 backdrop-blur-2xl">
        <div className="mx-auto flex h-16 max-w-[1480px] items-center justify-between gap-3 px-4 sm:px-6 lg:px-8">
          <button
            aria-label="返回登录首页"
            className="flex min-w-0 cursor-pointer items-center gap-3 text-left"
            onClick={onHome}
            title="返回登录首页"
            type="button"
          >
            <BorderBeam
              className="size-10 shrink-0 rounded-xl"
              colorFrom="var(--color-brand-light)"
              colorTo="var(--color-blue)"
              duration={9}
              pauseOnHover
              radius={12}
            >
              <div className="grid size-10 place-items-center rounded-xl bg-gradient-to-br from-brand to-blue text-on-brand shadow-lg shadow-brand/20 ring-1 ring-white/15">
                <ShieldCheck className="size-5" />
              </div>
            </BorderBeam>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <span className="truncate text-sm font-semibold tracking-tight">
                  Antigravity
                </span>
                <Badge
                  className="hidden h-4 border-border/70 px-1.5 text-[9px] uppercase tracking-[0.14em] sm:inline-flex"
                  size="sm"
                  variant="outline"
                >
                  Rebirth
                </Badge>
              </div>
              <div className="mt-0.5 hidden truncate text-[11px] text-muted-foreground sm:block">
                Continuity Operations Console
              </div>
            </div>
          </button>

          <div className="flex shrink-0 items-center gap-2">
            <div className="hidden md:block">
              <Badge
                className="h-8 gap-2 border-border/70 bg-card/65 px-3 text-[11px] backdrop-blur"
                variant="outline"
              >
                <StatusDot
                  pulse={chromeReady === true}
                  size="sm"
                  status={chromeReady ? "online" : "away"}
                />
                {chromeReady === null
                  ? "检测 Chrome"
                  : chromeReady
                    ? "就绪"
                    : "Chrome 未检测到"}
              </Badge>
            </div>
            <SmoothButton
              aria-label="打开快速操作面板"
              className="hidden sm:inline-flex"
              color="neutral"
              onClick={() => setPaletteOpen(true)}
              size="sm"
              variant="outline"
            >
              <Search />
              <span>快速操作</span>
              <kbd className="ml-1 rounded border border-border bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                ⌘K
              </kbd>
            </SmoothButton>
            <SmoothButton
              aria-label="打开快速操作面板"
              className="sm:hidden w-9 px-0"
              color="neutral"
              onClick={() => setPaletteOpen(true)}
              size="sm"
              variant="outline"
            >
              <Search />
            </SmoothButton>
            <div
              className="relative h-10 w-24 shrink-0 overflow-hidden rounded-full"
              title="切换日间 / 夜间主题"
            >
              <PixelToggle
                className="absolute left-0 top-1/2 w-full -translate-y-1/2"
                options={pixelThemeOptions}
              />
            </div>
            <div
              className="relative h-10 w-[118px] shrink-0 rounded-full sm:h-11 sm:w-[136px]"
              title="导入账号"
            >
              <LiquidCallCta
                className="h-full w-full"
                options={liquidImportOptions}
              />
            </div>
            {onLogout && (
              <SmoothButton
                aria-label="退出登录"
                className="w-9 shrink-0 px-0 sm:w-auto sm:px-3"
                color="neutral"
                onClick={() => void onLogout()}
                size="sm"
                title={
                  username
                    ? `当前管理员：${username} · 退出登录`
                    : "退出登录"
                }
                variant="outline"
              >
                <LogOut />
                <span className="hidden sm:inline">退出</span>
              </SmoothButton>
            )}
          </div>
        </div>

        <div className="border-t border-border/50">
          <div className="mx-auto max-w-[1480px] px-3 py-2 sm:px-6 lg:px-8">
            <TabsList
              className="no-scrollbar max-w-full overflow-x-auto rounded-full border border-border/65 bg-muted/70 p-1 shadow-inner"
              variant="pill"
            >
              {navItems.map((item) => (
                <TabsTab
                  className="h-9 shrink-0 gap-1 rounded-full px-2.5 py-2 text-[11px] data-active:text-foreground sm:gap-1.5 sm:px-3 sm:text-xs"
                  key={item.id}
                  value={item.id}
                >
                  {item.badge && item.badge > 0 ? (
                    <CountBadge count={item.badge} max={99} variant="count">
                      <span className="inline-flex">{item.icon}</span>
                    </CountBadge>
                  ) : (
                    item.icon
                  )}
                  <span className="sm:hidden">{item.mobileLabel}</span>
                  <span className="hidden sm:inline">{item.label}</span>
                </TabsTab>
              ))}
              <TabsIndicator />
            </TabsList>
          </div>
        </div>
      </header>

      {waitingTakeovers.length > 0 && (
        <div className="mx-auto max-w-[1480px] px-4 pt-3 sm:px-6 lg:px-8">
          <CollapsibleBanner
            action={
              <SmoothButton
                color="amber"
                onClick={() => setActiveTakeover(waitingTakeovers[0])}
                size="xs"
                variant="solid"
              >
                <MonitorPlay />
                立即接管
              </SmoothButton>
            }
            description="账号会暂停在原始代理、Chrome 实例与 Cookie 会话中，等待通过 noVNC 完成验证后继续原任务。"
            dismissible={false}
            icon={<AlertTriangle className="size-4" />}
            title={`当前有 ${waitingTakeovers.length} 个账号等待人工验证`}
            tone="amber"
          />
        </div>
      )}

      <main className="mx-auto w-full max-w-[1480px] flex-1 space-y-6 px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
        <section className="flex flex-wrap items-center gap-2">
            <Badge className="h-7 gap-1.5 border-border/70 bg-card/60 px-2.5" variant="outline">
              <span className="size-1.5 rounded-full bg-brand" />
              HTTP 协议引擎
            </Badge>
            <Badge className="h-7 gap-1.5 border-border/70 bg-card/60 px-2.5" variant="outline">
              <span className="size-1.5 rounded-full bg-blue" />
              有头 Chrome 辅助
            </Badge>
            <Badge className="h-7 gap-1.5 border-border/70 bg-card/60 px-2.5" variant="outline">
              <span className="size-1.5 rounded-full bg-amber" />
              noVNC 人工接管
            </Badge>
        </section>

        {summary ? (
          <KpiGrid summary={summary} />
        ) : (
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
            {Array.from({ length: 6 }, (_, i) => (
              <div
                className="surface-card h-[118px] animate-pulse bg-muted/55"
                key={i}
              />
            ))}
          </div>
        )}

        <AnimatePresence initial={false} mode="wait">
          <motion.section
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            initial={{ opacity: 0, y: 10 }}
            key={tab}
            transition={PAGE_TRANSITION}
          >
            {tab === "accounts" && (
              <div className="surface-card overflow-hidden">
                <div className="flex flex-wrap items-start justify-between gap-3 px-4 pb-4 pt-5 sm:px-5">
                  <SectionHeading
                    description="筛选与勾选批量操作作用于选中账号；工具栏“一键验活并申诉”作用于全部已导入账号。"
                    icon={<Users className="size-4" />}
                    title="账号验活与申诉队列"
                  />
                  <Badge className="mt-0.5 h-6 px-2.5" variant="secondary">
                    共 {total} 个账号
                  </Badge>
                </div>

                <div className="space-y-3 border-t border-border/60 bg-muted/18 px-4 py-4 sm:px-5">
                  <div className="flex flex-col gap-3 xl:flex-row xl:items-center xl:justify-between">
                    <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
                      <div className="relative min-w-[210px] flex-1 md:max-w-xs">
                        <Search className="pointer-events-none absolute left-3 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
                        <input
                          aria-label="搜索账号"
                          className="smooth-input h-9 pl-9 text-xs"
                          onChange={(e) => {
                            setSearch(e.target.value);
                            setPage(1);
                          }}
                          placeholder="搜索邮箱 / 备注..."
                          type="text"
                          value={search}
                        />
                      </div>
                      <Dropdown
                        align="left"
                        className="min-w-[136px]"
                        items={[
                          { value: "", label: "全部官方状态" },
                          { value: "ACTIVE", label: "Active（存活）" },
                          {
                            value: "APPEALABLE_SUSPENDED",
                            label: "Suspended（可申诉）",
                          },
                          {
                            value: "FAMILY_MANAGER_RESTRICTED",
                            label: "家庭管理员受限",
                          },
                          { value: "UNKNOWN", label: "未检测" },
                          { value: "CHECK_ERROR", label: "检测异常" },
                        ]}
                        label="官方状态筛选"
                        onChange={(value) => {
                          setStateFilter(value);
                          setPage(1);
                        }}
                        placeholder="全部官方状态"
                        value={stateFilter}
                      />
                      <Dropdown
                        align="left"
                        className="min-w-[132px]"
                        items={[
                          { value: "", label: "全部申诉状态" },
                          { value: "NOT_SUBMITTED", label: "未申诉" },
                          {
                            value: "ACCEPTED_PENDING_REVIEW",
                            label: "已受理·待复核",
                          },
                          { value: "RESOLVED_ACTIVE", label: "已复活确认" },
                          { value: "SUBMIT_FAILED", label: "申诉失败" },
                        ]}
                        label="申诉状态筛选"
                        onChange={(value) => {
                          setAppealFilter(value);
                          setPage(1);
                        }}
                        placeholder="全部申诉状态"
                        value={appealFilter}
                      />
                      <Dropdown
                        align="left"
                        className="min-w-[120px]"
                        items={[
                          { value: "", label: "全部分组" },
                          ...groups.map((g) => ({
                            value: String(g.id),
                            label: g.name,
                            hint: `${g.account_count}`,
                          })),
                        ]}
                        label="账号分组筛选"
                        onChange={(value) => {
                          setGroupFilter(value);
                          setPage(1);
                        }}
                        placeholder="全部分组"
                        value={groupFilter}
                      />
                      {activeFilterCount > 0 && (
                        <SmoothButton
                          color="neutral"
                          onClick={clearFilters}
                          size="xs"
                          variant="ghost"
                        >
                          <X />
                          清空筛选
                        </SmoothButton>
                      )}
                      <SmoothButton
                        aria-label="一键验活并申诉"
                        className="ml-auto"
                        color="accent"
                        disabled={
                          (summary?.total_accounts ?? 0) === 0 ||
                          hasPending
                        }
                        onClick={() => void runAllAccounts()}
                        size="sm"
                        title={
                          (summary?.total_accounts ?? 0) === 0
                            ? "暂无已导入账号"
                            : `对全部 ${summary?.total_accounts ?? 0} 个已导入账号执行一次验活并自动申诉`
                        }
                        variant="candy"
                      >
                        <ShieldCheck />
                        一键验活并申诉
                      </SmoothButton>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <SmoothButton asChild color="neutral" size="sm" variant="soft">
                        <a href="/api/accounts/export">
                          <Download />
                          导出 CSV
                        </a>
                      </SmoothButton>
                      <SmoothButton
                        aria-label="刷新列表"
                        className="w-9 px-0"
                        color="neutral"
                        onClick={() => void refreshAll()}
                        size="sm"
                        title="刷新列表"
                        variant="outline"
                      >
                        <RefreshCw />
                      </SmoothButton>
                    </div>
                  </div>

                  <AnimatePresence initial={false}>
                    {selectedIds.length > 0 && (
                      <motion.div
                        animate={{ height: "auto", opacity: 1 }}
                        className="overflow-hidden"
                        exit={{ height: 0, opacity: 0 }}
                        initial={{ height: 0, opacity: 0 }}
                        transition={{ duration: 0.18 }}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-brand/20 bg-brand/8 px-3 py-2.5">
                          <div className="flex items-center gap-2 text-xs">
                            <Badge variant="default">
                              {selectedIds.length} 已选
                            </Badge>
                            <span className="text-muted-foreground">
                              选择批量动作后将进入任务队列
                            </span>
                          </div>
                          <div className="flex flex-wrap items-center gap-2">
                            <SmoothButton
                              color="neutral"
                              onClick={() => void runBatchAction("check")}
                              size="xs"
                              variant="outline"
                            >
                              <RefreshCw />
                              批量验活
                            </SmoothButton>
                            <SmoothButton
                              color="accent"
                              onClick={() =>
                                void runBatchAction("check_and_appeal")
                              }
                              size="xs"
                              variant="solid"
                            >
                              <Play />
                              验活 + 申诉
                            </SmoothButton>
                            <SmoothButton
                              aria-label="清空已选账号"
                              className="w-7 px-0"
                              color="neutral"
                              onClick={() => setSelectedIds([])}
                              size="xs"
                              variant="ghost"
                            >
                              <X />
                            </SmoothButton>
                          </div>
                        </div>
                      </motion.div>
                    )}
                  </AnimatePresence>
                </div>

                <div className="overflow-x-auto border-t border-border/60">
                  <table className="w-full min-w-[1030px] text-left text-xs">
                    <thead className="whitespace-nowrap bg-muted/55 text-[11px] text-muted-foreground">
                      <tr>
                        <th className="w-10 px-4 py-3">
                          <input
                            aria-label="选择当前页全部账号"
                            checked={
                              accounts.length > 0 &&
                              selectedIds.length === accounts.length
                            }
                            className="size-3.5 rounded border-border accent-[var(--color-brand)]"
                            onChange={toggleSelectAll}
                            type="checkbox"
                          />
                        </th>
                        <th className="px-3 py-3 font-medium">邮箱 / 认证</th>
                        <th className="px-3 py-3 font-medium">
                          官方状态 · 申诉进度
                        </th>
                        <th className="px-3 py-3 font-medium">任务状态</th>
                        <th className="px-3 py-3 font-medium">代理 / 出口 IP</th>
                        <th className="px-3 py-3 font-medium">复查节奏</th>
                        <th className="px-4 py-3 text-right font-medium">操作</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border/55">
                      {accounts.length === 0 ? (
                        <tr>
                          <td colSpan={7} className="px-4 py-20 text-center">
                            <div className="mx-auto flex max-w-sm flex-col items-center">
                              <div className="grid size-12 place-items-center rounded-2xl bg-muted text-muted-foreground ring-1 ring-border">
                                <FolderOpen className="size-5" />
                              </div>
                              <div className="mt-3 text-sm font-medium">
                                {activeFilterCount > 0
                                  ? "没有匹配当前筛选的账号"
                                  : "账号队列还是空的"}
                              </div>
                              <div className="mt-1 text-xs leading-5 text-muted-foreground">
                                {activeFilterCount > 0
                                  ? "调整筛选条件，或者清空后查看全部账号。"
                                  : "支持单个添加与批量导入，邮箱、密码和 TOTP 密钥会加密存储。"}
                              </div>
                              <div className="mt-4">
                                {activeFilterCount > 0 ? (
                                  <SmoothButton
                                    color="neutral"
                                    onClick={clearFilters}
                                    size="sm"
                                    variant="outline"
                                  >
                                    <X />
                                    清空筛选
                                  </SmoothButton>
                                ) : (
                                  <SmoothButton
                                    color="accent"
                                    onClick={() => setImportOpen(true)}
                                    size="sm"
                                    variant="solid"
                                  >
                                    <Upload />
                                    导入第一批账号
                                  </SmoothButton>
                                )}
                              </div>
                            </div>
                          </td>
                        </tr>
                      ) : (
                        accounts.map((acc) => (
                          <tr
                            className="group state-transition hover:bg-muted/38"
                            key={acc.id}
                          >
                            <td className="px-4 py-3.5 align-top">
                              <input
                                aria-label={`选择账号 ${acc.email}`}
                                checked={selectedIds.includes(acc.id)}
                                className="mt-0.5 size-3.5 rounded border-border accent-[var(--color-brand)]"
                                onChange={() => toggleSelect(acc.id)}
                                type="checkbox"
                              />
                            </td>
                            <td className="px-3 py-3.5">
                              <button
                                className="mono max-w-[245px] truncate text-left font-semibold text-foreground transition-colors hover:text-brand-ink"
                                onClick={() => setDetailAccountId(acc.id)}
                                title={acc.email}
                                type="button"
                              >
                                {acc.email}
                              </button>
                              <div className="mt-1.5 flex items-center gap-1.5 whitespace-nowrap text-[10px] text-muted-foreground">
                                <span
                                  className={
                                    acc.has_totp_secret
                                      ? "text-green-ink"
                                      : "text-amber-ink"
                                  }
                                >
                                  {acc.has_totp_secret ? "2FA 已配" : "缺 2FA"}
                                </span>
                                <span className="text-border">/</span>
                                <span>
                                  {acc.session_valid ? "Cookie 有效" : "待登录"}
                                </span>
                                {acc.group_name && (
                                  <Badge
                                    className="ml-0.5 h-4 px-1.5 text-[9px]"
                                    size="sm"
                                    variant="secondary"
                                  >
                                    {acc.group_name}
                                  </Badge>
                                )}
                              </div>
                            </td>
                            <td className="max-w-[285px] px-3 py-3.5 align-top">
                              <div className="flex flex-wrap gap-1">
                                <OfficialStateBadge state={acc.official_state} />
                                <AppealStateBadge
                                  officialState={acc.official_state}
                                  state={acc.appeal_state}
                                />
                              </div>
                              {acc.last_error_message && (
                                <div
                                  className="mono mt-1.5 max-w-[270px] truncate text-[10px] text-destructive-ink"
                                  title={acc.last_error_message}
                                >
                                  {acc.last_error_code}: {acc.last_error_message}
                                </div>
                              )}
                            </td>
                            <td className="px-3 py-3.5 align-top">
                              <TaskStatusBadge status={acc.task_status} />
                            </td>
                            <td className="whitespace-nowrap px-3 py-3.5 align-top">
                              <div
                                className="max-w-[175px] truncate font-medium text-foreground/90"
                                title={acc.proxy_label || ""}
                              >
                                {acc.proxy_label || "服务器出口"}
                              </div>
                              <div className="mono mt-1 text-[10px] text-muted-foreground">
                                IP {acc.last_egress_ip || "—"}
                              </div>
                            </td>
                            <td className="whitespace-nowrap px-3 py-3.5 align-top">
                              <div className="font-medium text-foreground/90">
                                每 {acc.effective_recheck_interval_hours}h 复查
                              </div>
                              <div className="mt-1 text-[10px] text-muted-foreground">
                                {formatDateTime(acc.next_check_at)}
                              </div>
                            </td>
                            <td className="px-4 py-3.5 align-top">
                              <div className="flex justify-end gap-1 whitespace-nowrap">
                                {acc.active_takeover_id && (
                                  <SmoothButton
                                    color="amber"
                                    onClick={() => {
                                      const found = takeovers.find(
                                        (t) => t.id === acc.active_takeover_id
                                      );
                                      if (found) setActiveTakeover(found);
                                    }}
                                    size="xs"
                                    variant="soft"
                                  >
                                    <MonitorPlay />
                                    noVNC
                                  </SmoothButton>
                                )}
                                <SmoothButton
                                  color={canAppeal(acc.official_state) ? "accent" : "neutral"}
                                  onClick={() => {
                                    const primary = primaryActionFor(acc.official_state);
                                    void runBatchAction(primary.action, [acc.id]);
                                  }}
                                  size="xs"
                                  variant={canAppeal(acc.official_state) ? "soft" : "outline"}
                                >
                                  <Play />
                                  {primaryActionFor(acc.official_state).label}
                                </SmoothButton>
                                <SmoothButton
                                  color="neutral"
                                  onClick={() => setDetailAccountId(acc.id)}
                                  size="xs"
                                  variant="ghost"
                                >
                                  详情
                                </SmoothButton>
                                <HoldToConfirm
                                  confirmLabel="已删除"
                                  duration={900}
                                  onConfirm={() =>
                                    void handleDeleteAccount(acc.id, acc.email)
                                  }
                                  resetAfter={800}
                                  size="xs"
                                >
                                  <Trash2 className="size-3" />
                                  删除
                                </HoldToConfirm>
                              </div>
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>

                <div className="flex items-center justify-between gap-3 border-t border-border/60 bg-muted/18 px-4 py-3 text-[11px] text-muted-foreground sm:px-5">
                  <div className="flex items-center gap-2">
                    <StatusDot size="sm" status="online" />
                    共 <strong className="tabular text-foreground">{total}</strong>{" "}
                    个账号 · 第 <span className="tabular">{page}</span> 页
                  </div>
                  <Pagination
                    count={Math.max(1, Math.ceil(total / 50))}
                    label="账号列表分页"
                    onPageChange={setPage}
                    page={page}
                  />
                </div>
              </div>
            )}

            {tab === "takeovers" && (
              <div className="surface-card overflow-hidden">
                <div className="flex flex-wrap items-start justify-between gap-3 px-4 py-5 sm:px-5">
                  <SectionHeading
                    description="遇到 CAPTCHA 时保持原代理、Chrome 实例与 Cookie，接管完成后继续原始任务。"
                    icon={<MonitorPlay className="size-4" />}
                    title="人工验证接管中心"
                  />
                  <Badge
                    className="mt-0.5 h-6 gap-1.5 px-2.5"
                    variant={waitingTakeovers.length ? "warning" : "success"}
                  >
                    <StatusDot
                      pulse={waitingTakeovers.length > 0}
                      size="sm"
                      status={waitingTakeovers.length ? "away" : "online"}
                    />
                    {waitingTakeovers.length
                      ? `${waitingTakeovers.length} 个等待处理`
                      : "队列已清空"}
                  </Badge>
                </div>
                <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border/60 bg-muted/18 px-4 py-2.5 text-[11px] text-muted-foreground sm:px-5">
                  <span>
                    共 {takeovers.length} 条记录 · 仅历史记录可删除
                  </span>
                  {takeovers.some((t) => t.status !== "WAITING" && t.status !== "IN_PROGRESS") && (
                    <HoldToConfirm
                      confirmLabel="已清理"
                      duration={900}
                      onConfirm={() => void handleClearTakeovers()}
                      resetAfter={800}
                      size="xs"
                    >
                      <Trash2 className="size-3" />
                      清理历史记录
                    </HoldToConfirm>
                  )}
                </div>
                <div className="divide-y divide-border/55 border-t border-border/60">
                  {takeovers.length === 0 ? (
                    <EmptyState
                      description="触发 Google CAPTCHA 或二次风控后，接管会话会自动出现在这里。"
                      icon={<MonitorPlay className="size-5" />}
                      title="当前没有人工接管记录"
                    />
                  ) : (
                    takeovers.map((tk) => (
                      <div
                        className="flex flex-wrap items-center justify-between gap-4 px-4 py-4 transition-colors hover:bg-muted/35 sm:px-5"
                        key={tk.id}
                      >
                        <div className="flex min-w-0 items-start gap-3">
                          <div className="grid size-10 shrink-0 place-items-center rounded-xl bg-amber/12 text-amber-ink ring-1 ring-amber/20">
                            <MonitorPlay className="size-4" />
                          </div>
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="mono truncate text-sm font-semibold">
                                {tk.account_email || `账号 #${tk.account_id}`}
                              </span>
                              <TakeoverStatusBadge status={tk.status} />
                            </div>
                            <div className="mt-1 text-xs text-muted-foreground">
                              {tk.reason}
                            </div>
                            <div className="mono mt-1.5 text-[10px] text-muted-foreground/80">
                              代理 {tk.proxy_masked || "直连"} · 创建于{" "}
                              {formatDateTime(tk.created_at)}
                            </div>
                          </div>
                        </div>
                        <div className="flex shrink-0 items-center gap-2">
                          {tk.status === "WAITING" && (
                            <SmoothButton
                              color="amber"
                              onClick={() => setActiveTakeover(tk)}
                              size="sm"
                              variant="solid"
                            >
                              <MonitorPlay />
                              打开 noVNC 接管
                            </SmoothButton>
                          )}
                          {tk.status !== "WAITING" && tk.status !== "IN_PROGRESS" && (
                            <HoldToConfirm
                              confirmLabel="已删除"
                              duration={900}
                              onConfirm={() => void handleDeleteTakeover(tk)}
                              resetAfter={800}
                              size="xs"
                            >
                              <Trash2 className="size-3" />
                              删除
                            </HoldToConfirm>
                          )}
                        </div>
                      </div>
                    ))
                  )}
                </div>
              </div>
            )}

            {tab === "proxies" && (
              <ProxiesAndGroupsPage
                groups={groups}
                onRefresh={refreshAll}
                proxies={proxies}
              />
            )}

            {tab === "evidence" && (
              <div className="space-y-5">
                <div className="surface-card p-4 sm:p-5">
                  <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
                    <SectionHeading
                      description="登录、验活与申诉关键节点的页面快照，每张卡片标注所属账号邮箱。"
                      icon={<Camera className="size-4" />}
                      title="最新截图留证"
                    />
                    <div className="flex items-center gap-2">
                      <Badge className="h-6 px-2.5" variant="secondary">
                        {screenshots.length} 张
                      </Badge>
                      {screenshots.length > 0 && (
                        <HoldToConfirm
                          confirmLabel="已清空"
                          duration={900}
                          onConfirm={() => void handleClearScreenshots()}
                          resetAfter={800}
                          size="xs"
                        >
                          <Trash2 className="size-3" />
                          清空全部
                        </HoldToConfirm>
                      )}
                    </div>
                  </div>
                  {screenshots.length === 0 ? (
                    <EmptyState
                      compact
                      description="账号执行登录或验活任务后，截图会汇总在这里。"
                      icon={<ImageIcon className="size-5" />}
                      title="暂无截图记录"
                    />
                  ) : (
                    <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4">
                      {screenshots.map((s) => (
                        <div
                          className="group relative overflow-hidden rounded-2xl border border-border/70 bg-card text-left shadow-sm transition-[border-color,transform,box-shadow] duration-200 hover:-translate-y-1 hover:border-brand/35 hover:shadow-lg hover:shadow-brand/8"
                          key={s.id}
                        >
                          <button
                            aria-label={`预览 ${s.account_email || s.event_type} 的截图`}
                            className="block w-full text-left focus-ring"
                            onClick={() => setPreviewImg(s.url)}
                            type="button"
                          >
                            <div className="aspect-[16/10] overflow-hidden bg-muted">
                              <img
                                alt={s.event_type}
                                className="size-full object-cover transition-transform duration-500 group-hover:scale-[1.035]"
                                loading="lazy"
                                src={s.url}
                              />
                            </div>
                          </button>
                          <div className="space-y-1 p-3">
                            <div className="flex items-center justify-between gap-2">
                              <span className="truncate text-xs font-semibold">
                                {s.event_type}
                              </span>
                              <span className="size-1.5 shrink-0 rounded-full bg-brand" />
                            </div>
                            <div
                              className="mono truncate text-[10px] font-medium text-foreground/80"
                              title={s.account_email || `账号 #${s.account_id}`}
                            >
                              {s.account_email || `账号 #${s.account_id}`}
                            </div>
                            {s.note && (
                              <div className="truncate text-[10px] text-muted-foreground">
                                {s.note}
                              </div>
                            )}
                            <div className="flex items-center justify-between gap-2 pt-0.5">
                              <span className="text-[10px] text-muted-foreground/75">
                                {formatDateTime(s.created_at)}
                              </span>
                              <HoldToConfirm
                                confirmLabel="已删除"
                                duration={900}
                                onConfirm={() => void handleDeleteScreenshot(s)}
                                resetAfter={800}
                                size="xs"
                              >
                                <Trash2 className="size-3" />
                                删除
                              </HoldToConfirm>
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                <div className="surface-card overflow-hidden">
                  <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-4 sm:px-5">
                    <SectionHeading
                      description="验活与申诉任务的引擎、结果及原始 RPC 状态码；执行中的流水不会被清理。"
                      icon={<History className="size-4" />}
                      title="最近任务执行流水"
                    />
                    <div className="flex items-center gap-2">
                      <Badge className="h-6 px-2.5" variant="secondary">
                        {runs.length} 条
                      </Badge>
                      {runs.length > 0 && (
                        <HoldToConfirm
                          confirmLabel="已清理"
                          duration={900}
                          onConfirm={() => void handleClearRuns()}
                          resetAfter={800}
                          size="xs"
                        >
                          <Trash2 className="size-3" />
                          清空流水
                        </HoldToConfirm>
                      )}
                    </div>
                  </div>
                  <div className="overflow-x-auto border-t border-border/60">
                    <table className="w-full min-w-[900px] text-left text-xs">
                      <thead className="whitespace-nowrap bg-muted/55 text-[11px] text-muted-foreground">
                        <tr>
                          <th className="px-4 py-3 font-medium">账号</th>
                          <th className="px-4 py-3 font-medium">任务 / 引擎</th>
                          <th className="px-4 py-3 font-medium">结果</th>
                          <th className="px-4 py-3 font-medium">RPC 原始码</th>
                          <th className="px-4 py-3 font-medium">出口 IP</th>
                          <th className="px-4 py-3 font-medium">开始时间</th>
                          <th className="px-4 py-3 text-right font-medium">操作</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/55">
                        {runs.length === 0 ? (
                          <tr>
                            <td colSpan={7}>
                              <EmptyState
                                compact
                                description="任务开始执行后，结果会实时出现在这里。"
                                icon={<Activity className="size-5" />}
                                title="暂无执行流水"
                              />
                            </td>
                          </tr>
                        ) : (
                          runs.map((r) => (
                            <tr
                              className="transition-colors hover:bg-muted/38"
                              key={r.id}
                            >
                              <td className="mono px-4 py-3 font-medium">
                                {r.account_email || `#${r.account_id}`}
                              </td>
                              <td className="whitespace-nowrap px-4 py-3 text-muted-foreground">
                                <span className="text-foreground/90">
                                  {r.run_type}
                                </span>{" "}
                                · {r.engine}
                              </td>
                              <td className="px-4 py-3">
                                <RunStatusBadge status={r.status} />
                                {r.error_code && (
                                  <span className="mono ml-1.5 text-[10px] text-destructive-ink">
                                    {r.error_code}
                                  </span>
                                )}
                              </td>
                              <td className="mono whitespace-nowrap px-4 py-3 text-muted-foreground">
                                x1XYxc={r.rpc_state_raw ?? "—"} / UA1Goc=
                                {r.rpc_outcome_raw ?? "—"}
                              </td>
                              <td className="mono px-4 py-3 text-[11px] text-muted-foreground">
                                {r.egress_ip || "—"}
                              </td>
                              <td className="whitespace-nowrap px-4 py-3 text-[11px] text-muted-foreground">
                                {formatDateTime(r.started_at)}
                              </td>
                              <td className="px-4 py-3 text-right">
                                {r.status === "RUNNING" || r.status === "WAITING_CAPTCHA" ? (
                                  <span className="text-[10px] text-muted-foreground/70">
                                    执行中
                                  </span>
                                ) : (
                                  <HoldToConfirm
                                    confirmLabel="已删除"
                                    duration={900}
                                    onConfirm={() => void handleDeleteRun(r)}
                                    resetAfter={800}
                                    size="xs"
                                  >
                                    <Trash2 className="size-3" />
                                    删除
                                  </HoldToConfirm>
                                )}
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>
            )}

            {tab === "settings" && <SettingsPage onSaved={refreshAll} />}
          </motion.section>
        </AnimatePresence>
      </main>

      <footer className="mx-auto w-full max-w-[1480px] px-4 pb-6 text-[10px] text-muted-foreground/70 sm:px-6 lg:px-8">
        Antigravity Rebirth Console · HTTP-first operations · 127.0.0.1 本地控制面
      </footer>

      <ImportModal
        groups={groups}
        onClose={() => setImportOpen(false)}
        onImported={refreshAll}
        open={importOpen}
        proxies={proxies}
      />

      <AccountDetailDrawer
        accountId={detailAccountId}
        groups={groups}
        onClose={() => setDetailAccountId(null)}
        onTriggerOperation={runOperation}
        onUpdated={refreshAll}
        operation={operation}
        proxies={proxies}
      />

      <OperationResultDialog
        onClose={closeOperation}
        onOpenAccount={handleOpenAccountFromOperation}
        onOpenTakeover={handleOpenTakeoverFromOperation}
        operation={operation}
      />

      <NoVncModal
        onClose={() => setActiveTakeover(null)}
        onResolved={refreshAll}
        session={activeTakeover}
      />

      <Lightbox
        alt="证据截图预览"
        caption="滚轮缩放 · 拖拽平移 · Esc 退出"
        onClose={() => setPreviewImg(null)}
        open={previewImg !== null}
        src={previewImg ?? ""}
      />

      <CommandPalette
        emptyLabel="没有匹配的命令或页面"
        footerHints={{ move: "选择", open: "执行", close: "关闭" }}
        items={commandItems}
        label="快速操作面板"
        maxRows={8}
        onDismiss={() => setPaletteOpen(false)}
        onSelect={handleCommandSelect}
        open={paletteOpen}
        placeholder="搜索页面、操作或关键词…"
      />
    </TabsRoot>
  );
}

function KpiGrid({ summary }: { summary: DashboardSummary }) {
  const activeRate = summary.total_accounts
    ? Math.round((summary.active_accounts / summary.total_accounts) * 100)
    : 0;
  const unhealthyProxies = Math.max(
    summary.total_proxies - summary.healthy_proxies,
    0
  );

  return (
    <section className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
      <StatCard
        hint="当前已纳管"
        icon={<Users />}
        label="账号总数"
        tone="brand"
        value={summary.total_accounts}
      />
      <StatCard
        hint={`${activeRate}% 当前存活率`}
        icon={<ShieldCheck />}
        label="已存活 / 复活"
        tone="green"
        value={summary.active_accounts}
      />
      <StatCard
        hint={`${summary.family_restricted} 个家庭组受限`}
        icon={<AlertTriangle />}
        label="封禁 · 待申诉"
        tone="destructive"
        value={summary.suspended_pending_appeal}
      />
      <StatCard
        hint={`${summary.total_appeals_submitted} 次累计申诉`}
        icon={<Clock3 />}
        label="已申诉 · 待复核"
        tone="blue"
        value={summary.appeal_pending_review}
      />
      <StatCard
        beam={summary.waiting_captcha > 0}
        hint={
          summary.waiting_captcha > 0 ? "需要人工接管" : "当前队列清空"
        }
        icon={<MonitorPlay />}
        label="待人工验证"
        tone="amber"
        value={summary.waiting_captcha}
      />
      <StatCard
        hint={`${unhealthyProxies} 个节点待关注`}
        icon={<Globe />}
        label="代理节点"
        tone="brand"
        value={`${summary.healthy_proxies}/${summary.total_proxies}`}
      />
    </section>
  );
}

function StatCard({
  beam = false,
  hint,
  icon,
  label,
  tone,
  value,
}: {
  beam?: boolean;
  hint: string;
  icon: React.ReactNode;
  label: string;
  tone: StatTone;
  value: number | string;
}) {
  const style = TONE_STYLES[tone];
  const card = (
    <div className="surface-card group relative h-full overflow-hidden p-4">
      <div
        className={`pointer-events-none absolute -right-10 -top-12 size-28 rounded-full bg-gradient-to-br ${style.glow} to-transparent blur-2xl`}
      />
      <div className="relative flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="truncate text-[11px] font-medium text-muted-foreground">
            {label}
          </div>
          <div
            className={`mt-2 text-[1.65rem] font-semibold leading-none tracking-[-0.04em] ${style.value}`}
          >
            {typeof value === "number" ? (
              <PriceFlow value={value} />
            ) : (
              <span className="tabular">{value}</span>
            )}
          </div>
        </div>
        <div
          className={`grid size-9 shrink-0 -rotate-0 place-items-center rounded-xl ring-1 transition-transform duration-200 group-hover:-translate-y-0.5 group-hover:-rotate-3 ${style.icon} [&_svg]:size-4`}
        >
          {icon}
        </div>
      </div>
      <div className="relative mt-3 flex items-center gap-1.5 text-[10px] text-muted-foreground">
        <span className={`size-1.5 rounded-full ${style.value.replace("text-", "bg-")}`} />
        <span className="truncate">{hint}</span>
      </div>
    </div>
  );

  return (
    <motion.div
      className="h-full"
      transition={{ duration: 0.18, ease: [0.23, 1, 0.32, 1] }}
      whileHover={{ y: -2 }}
    >
      {beam ? (
        <BorderBeam
          className="h-full rounded-[var(--radius-2xl)]"
          colorFrom="var(--color-amber)"
          colorTo="var(--color-brand-light)"
          duration={5.5}
          radius={22}
          size={58}
        >
          {card}
        </BorderBeam>
      ) : (
        card
      )}
    </motion.div>
  );
}

function SectionHeading({
  description,
  icon,
  title,
}: {
  description: string;
  icon: React.ReactNode;
  title: string;
}) {
  return (
    <div className="flex items-start gap-3">
      <div className="grid size-9 shrink-0 place-items-center rounded-xl bg-brand/10 text-brand-ink ring-1 ring-brand/15 [&_svg]:size-4">
        {icon}
      </div>
      <div>
        <h2 className="text-sm font-semibold tracking-tight">{title}</h2>
        <p className="mt-0.5 max-w-2xl text-[11px] leading-5 text-muted-foreground">
          {description}
        </p>
      </div>
    </div>
  );
}

function EmptyState({
  compact = false,
  description,
  icon,
  title,
}: {
  compact?: boolean;
  description: string;
  icon: React.ReactNode;
  title: string;
}) {
  return (
    <div
      className={`flex flex-col items-center justify-center px-4 text-center ${
        compact ? "py-10" : "py-16"
      }`}
    >
      <div className="grid size-11 place-items-center rounded-2xl bg-muted text-muted-foreground ring-1 ring-border">
        {icon}
      </div>
      <div className="mt-3 text-sm font-medium">{title}</div>
      <div className="mt-1 max-w-md text-xs leading-5 text-muted-foreground">
        {description}
      </div>
    </div>
  );
}

function TakeoverStatusBadge({ status }: { status: string }) {
  const config: Record<
    string,
    {
      label: string;
      variant: "warning" | "success" | "secondary" | "destructive";
      dot: "online" | "busy" | "away" | "offline";
    }
  > = {
    WAITING: {
      label: "等待接管",
      variant: "warning",
      dot: "away",
    },
    IN_PROGRESS: {
      label: "接管中",
      variant: "warning",
      dot: "away",
    },
    COMPLETED: {
      label: "已完成",
      variant: "success",
      dot: "online",
    },
    CANCELLED: {
      label: "已取消",
      variant: "secondary",
      dot: "offline",
    },
    EXPIRED: {
      label: "已过期",
      variant: "secondary",
      dot: "offline",
    },
  };
  const item = config[status] ?? {
    label: status,
    variant: "secondary" as const,
    dot: "offline" as const,
  };
  return (
    <Badge className="h-5 gap-1.5 px-2 text-[10px]" variant={item.variant}>
      <StatusDot
        pulse={status === "WAITING" || status === "IN_PROGRESS"}
        size="sm"
        status={item.dot}
      />
      {item.label}
    </Badge>
  );
}

function RunStatusBadge({ status }: { status: string }) {
  const config: Record<
    string,
    { label: string; variant: "success" | "destructive" | "warning" }
  > = {
    SUCCEEDED: { label: "成功", variant: "success" },
    FAILED: { label: "失败", variant: "destructive" },
    RUNNING: { label: "执行中", variant: "warning" },
    QUEUED: { label: "排队中", variant: "warning" },
  };
  const item =
    config[status] ??
    ({ label: status, variant: "warning" } as const);
  return (
    <Badge className="h-5 px-2 text-[10px]" variant={item.variant}>
      {item.label}
    </Badge>
  );
}
