import React, { useState } from "react";
import { Plus, Trash2, Activity, Wand2, FolderKanban, Globe } from "lucide-react";
import { motion } from "motion/react";
import { api } from "../api/client";
import { spring } from "../lib/springs";
import type { AccountGroup, ProxyEndpoint } from "../types";
import { formatDateTime } from "../components/StatusBadge";
import Badge, { StatusDot } from "../components/smoothui/badge";
import SmoothButton from "../components/smoothui/smooth-button";
import { toast } from "../components/smoothui/toast";
import { HoldToConfirm } from "../components/interior/hold-to-confirm";
import { QuotaRing } from "../components/interior/quota-ring";
import { SegmentMeter } from "../components/interior/segment-meter";

interface Props {
  proxies: ProxyEndpoint[];
  groups: AccountGroup[];
  onRefresh: () => void;
}

export const ProxiesAndGroupsPage: React.FC<Props> = ({ proxies, groups, onRefresh }) => {
  const [bulkText, setBulkText] = useState("");
  const [region, setRegion] = useState("US");
  const [maxAcc, setMaxAcc] = useState(5);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  // Group form
  const [groupName, setGroupName] = useState("");
  const [groupRecheck, setGroupRecheck] = useState("24");
  const [groupCooldown, setGroupCooldown] = useState("24");
  const [groupShotPolicy, setGroupShotPolicy] = useState("every_check");
  const [groupAppealMode, setGroupAppealMode] = useState("browser_hybrid");

  const handleBulkProxies = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!bulkText.trim()) return;
    setMsg(null);
    const res = await api.bulkImportProxies({
      raw_text: bulkText,
      default_region: region || undefined,
      default_max_accounts: maxAcc,
    });
    const text = `代理导入完成：新增 ${res.created} 条，失败 ${res.errors.length} 条`;
    setMsg(text);
    toast.success(text);
    setBulkText("");
    onRefresh();
  };

  const handleProbe = async (id: number) => {
    setBusyId(id);
    try {
      await api.probeProxy(id);
      toast.info("代理健康与出口 IP 检测完成");
      onRefresh();
    } finally {
      setBusyId(null);
    }
  };

  const handleAutoAssign = async () => {
    const res = await api.autoAssignProxies();
    const text = `粘性代理自动分配完成：新绑定 ${res.assigned} 个账号，剩余未分配 ${res.remaining_unassigned} 个`;
    setMsg(text);
    toast.success(text);
    onRefresh();
  };

  const handleCreateGroup = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!groupName.trim()) return;
    const createdName = groupName.trim();
    await api.createGroup({
      name: createdName,
      recheck_interval_hours: groupRecheck ? Number(groupRecheck) : null,
      appeal_cooldown_hours: groupCooldown ? Number(groupCooldown) : null,
      screenshot_policy: groupShotPolicy || null,
      appeal_mode: groupAppealMode || null,
      auto_appeal: false,
    });
    setGroupName("");
    const text = `已创建分组 ${createdName}`;
    setMsg(text);
    toast.success(text);
    onRefresh();
  };

  const totalProxyCapacity = proxies.reduce((sum, p) => sum + p.max_accounts, 0);
  const totalBoundAccounts = proxies.reduce((sum, p) => sum + p.bound_accounts, 0);

  return (
    <div className="space-y-6">
      {msg && (
        <motion.div
          initial={{ opacity: 0, y: -6 }}
          animate={{ opacity: 1, y: 0 }}
          transition={spring.moderate}
          className="rounded-xl border border-brand/25 bg-brand/10 px-4 py-2.5 text-xs font-medium text-brand-ink"
        >
          {msg}
        </motion.div>
      )}

      {/* Sticky Proxy Pool */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        <form onSubmit={handleBulkProxies} className="rounded-2xl bg-card border border-border p-5 space-y-3 shadow-xs">
          <div className="flex items-center gap-2 text-sm font-semibold text-foreground">
            <Globe className="w-4 h-4 text-brand-ink" /> 批量添加代理池
          </div>
          <p className="text-xs text-muted-foreground leading-relaxed">
            每行一条，支持 <span className="mono">http://user:pass@host:port</span>、<span className="mono">socks5://...</span> 或 <span className="mono">host:port:user:pass</span>。账号未绑定代理时默认走服务器出口 IP。
          </p>
          <textarea
            rows={6}
            value={bulkText}
            onChange={(e) => setBulkText(e.target.value)}
            placeholder={"http://user:pass@1.2.3.4:8080\nsocks5://1.2.3.5:1080"}
            className="smooth-input mono leading-relaxed"
          />
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs text-muted-foreground mb-1">默认地区标签</label>
              <input
                type="text"
                value={region}
                onChange={(e) => setRegion(e.target.value)}
                className="smooth-input"
              />
            </div>
            <div>
              <label className="block text-xs text-muted-foreground mb-1">单节点最大账号数</label>
              <input
                type="number"
                min={1}
                max={500}
                value={maxAcc}
                onChange={(e) => setMaxAcc(Number(e.target.value))}
                className="smooth-input"
              />
            </div>
          </div>
          <SmoothButton type="submit" variant="candy" color="accent" size="sm" className="w-full">
            <Plus className="w-3.5 h-3.5" /> 导入代理节点
          </SmoothButton>
        </form>

        <div className="lg:col-span-2 rounded-2xl bg-card border border-border overflow-hidden flex flex-col shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-4 border-b border-border">
            <div>
              <h3 className="text-sm font-semibold text-foreground">粘性代理节点 ({proxies.length})</h3>
              <p className="text-xs text-muted-foreground mt-0.5">单个账号登录与后续验活严格固定同一代理，绝不中途切换 IP</p>
            </div>
            <SmoothButton type="button" variant="soft" color="accent" size="xs" onClick={handleAutoAssign}>
              <Wand2 className="w-3.5 h-3.5" /> 为未分配账号自动绑定代理
            </SmoothButton>
          </div>
          {proxies.length > 0 && totalProxyCapacity > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-4 border-b border-border/70 bg-muted/20 px-5 py-3">
              <QuotaRing
                format={(n) => n.toLocaleString("zh-CN")}
                label="代理池容量占用"
                leftSuffix="个可用"
                max={totalProxyCapacity}
                separator=" / "
                statusLabels={{
                  good: "余量充足",
                  warn: "接近上限",
                  over: "接近满额",
                }}
                unit="账号"
                value={totalBoundAccounts}
              />
              <div className="max-w-xs text-[11px] leading-5 text-muted-foreground">
                容量按节点 <span className="mono">max_accounts</span> 汇总；绑定比例超过 70% 会进入预警区间，90% 以上提示补充节点。
              </div>
            </div>
          )}
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-left text-xs">
              <thead className="bg-primary/60 text-muted-foreground border-b border-border whitespace-nowrap">
                <tr>
                  <th className="px-4 py-2.5 font-medium">节点</th>
                  <th className="px-4 py-2.5 font-medium">状态 / 出口 IP</th>
                  <th className="px-4 py-2.5 font-medium">负载</th>
                  <th className="px-4 py-2.5 font-medium">最近检测</th>
                  <th className="px-4 py-2.5 font-medium text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/70">
                {proxies.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-10 text-center text-muted-foreground">
                      暂无代理节点（未配置时自动使用服务器直连出口）
                    </td>
                  </tr>
                ) : (
                  proxies.map((p) => {
                    const ratio = p.max_accounts > 0 ? Math.min(100, Math.round((p.bound_accounts / p.max_accounts) * 100)) : 0;
                    return (
                      <tr key={p.id} className="hover:bg-primary/40 transition-colors">
                        <td className="px-4 py-3">
                          <div className="font-medium text-foreground">{p.name}</div>
                          <div className="text-[11px] text-muted-foreground mono">{p.proxy_url_masked}</div>
                        </td>
                        <td className="px-4 py-3">
                          <Badge
                            variant="outline"
                            className={`h-5 gap-1.5 px-2 text-[11px] ${
                              p.status === "HEALTHY"
                                ? "border-emerald-500/30 bg-emerald-500/12 text-emerald-700 dark:text-emerald-300"
                                : p.status === "DEAD"
                                ? "border-rose-500/30 bg-rose-500/12 text-rose-700 dark:text-rose-300"
                                : "border-border bg-muted text-muted-foreground"
                            }`}
                          >
                            <StatusDot
                              size="sm"
                              status={p.status === "HEALTHY" ? "online" : p.status === "DEAD" ? "busy" : "offline"}
                              pulse={p.status === "HEALTHY"}
                            />
                            {p.status}
                          </Badge>
                          {p.last_egress_ip && (
                            <div className="text-[11px] text-muted-foreground mono mt-1">
                              {p.last_egress_ip} ({p.last_latency_ms ?? "?"}ms)
                            </div>
                          )}
                        </td>
                        <td className="px-4 py-3 min-w-[110px]">
                          <SegmentMeter
                            compact
                            format={(n) => String(n)}
                            label={`${p.name} 负载`}
                            max={Math.max(1, p.max_accounts)}
                            segments={14}
                            showHeader={false}
                            value={p.bound_accounts}
                          />
                          <div className="mt-1 flex items-center justify-between text-[11px] mono text-foreground">
                            <span>{p.bound_accounts} / {p.max_accounts}</span>
                            <span className="text-muted-foreground">{ratio}%</span>
                          </div>
                        </td>
                        <td className="px-4 py-3 text-muted-foreground whitespace-nowrap">{formatDateTime(p.last_checked_at)}</td>
                        <td className="px-4 py-3 text-right whitespace-nowrap space-x-1">
                          <SmoothButton
                            type="button"
                            variant="outline"
                            size="xs"
                            loading={busyId === p.id}
                            onClick={() => handleProbe(p.id)}
                          >
                            <Activity className="w-3 h-3" /> 测活
                          </SmoothButton>
                          <HoldToConfirm
                            confirmLabel="已删除"
                            duration={900}
                            onConfirm={() => {
                              void api.deleteProxy(p.id).then(() => {
                                toast.info(`已删除代理节点 ${p.name}`);
                                onRefresh();
                              });
                            }}
                            resetAfter={800}
                            size="xs"
                          >
                            <Trash2 className="size-3" />
                            删除
                          </HoldToConfirm>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      {/* Account Groups */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        <form onSubmit={handleCreateGroup} className="rounded-2xl bg-card border border-border p-5 space-y-3 shadow-xs">
          <div className="flex items-center gap-2 text-sm font-semibold text-foreground">
            <FolderKanban className="w-4 h-4 text-brand-ink" /> 新建账号分组策略
          </div>
          <div>
            <label className="block text-xs text-muted-foreground mb-1">分组名称 *</label>
            <input
              type="text"
              required
              value={groupName}
              onChange={(e) => setGroupName(e.target.value)}
              placeholder="例如: 高频复活批 / 日常巡检批"
              className="smooth-input"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs text-muted-foreground mb-1">复查间隔(小时)</label>
              <input
                type="number"
                min={1}
                max={720}
                value={groupRecheck}
                onChange={(e) => setGroupRecheck(e.target.value)}
                className="smooth-input"
              />
            </div>
            <div>
              <label className="block text-xs text-muted-foreground mb-1">申诉冷却(小时)</label>
              <input
                type="number"
                min={1}
                max={720}
                value={groupCooldown}
                onChange={(e) => setGroupCooldown(e.target.value)}
                className="smooth-input"
              />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs text-muted-foreground mb-1">截图留证</label>
              <select
                value={groupShotPolicy}
                onChange={(e) => setGroupShotPolicy(e.target.value)}
                className="smooth-select w-full"
              >
                <option value="every_check">每次复查截图</option>
                <option value="key_events">仅关键事件</option>
                <option value="off">关闭</option>
              </select>
            </div>
            <div>
              <label className="block text-xs text-muted-foreground mb-1">申诉模式</label>
              <select
                value={groupAppealMode}
                onChange={(e) => setGroupAppealMode(e.target.value)}
                className="smooth-select w-full"
              >
                <option value="browser_hybrid">有头混合+真实截图</option>
                <option value="http">纯 HTTP UA1Goc</option>
              </select>
            </div>
          </div>
          <SmoothButton type="submit" variant="solid" color="neutral" size="sm" className="w-full">
            创建分组
          </SmoothButton>
        </form>

        <div className="lg:col-span-2 rounded-2xl bg-card border border-border overflow-hidden shadow-xs">
          <div className="px-5 py-4 border-b border-border">
            <h3 className="text-sm font-semibold text-foreground">已有分组 ({groups.length})</h3>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-left text-xs">
              <thead className="bg-primary/60 text-muted-foreground border-b border-border whitespace-nowrap">
                <tr>
                  <th className="px-4 py-2.5 font-medium">名称</th>
                  <th className="px-4 py-2.5 font-medium">账号数</th>
                  <th className="px-4 py-2.5 font-medium">复查/冷却</th>
                  <th className="px-4 py-2.5 font-medium">截图/申诉模式</th>
                  <th className="px-4 py-2.5 font-medium text-right">删除</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/70">
                {groups.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-10 text-center text-muted-foreground">
                      暂无分组，所有账号将直接继承全局配置
                    </td>
                  </tr>
                ) : (
                  groups.map((g) => (
                    <tr key={g.id} className="hover:bg-primary/40 transition-colors">
                      <td className="px-4 py-3 font-medium text-foreground">{g.name}</td>
                      <td className="px-4 py-3 mono text-foreground">{g.account_count}</td>
                      <td className="px-4 py-3 mono text-foreground">
                        {g.recheck_interval_hours ?? "全局"}h / {g.appeal_cooldown_hours ?? "全局"}h
                      </td>
                      <td className="px-4 py-3 text-muted-foreground">
                        {g.screenshot_policy || "全局"} · {g.appeal_mode || "全局"}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <HoldToConfirm
                          confirmLabel="已删除"
                          duration={900}
                          onConfirm={() => {
                            void api.deleteGroup(g.id).then(() => {
                              toast.info(`已删除分组 ${g.name}`);
                              onRefresh();
                            });
                          }}
                          resetAfter={800}
                          size="xs"
                        >
                          <Trash2 className="size-3" />
                          删除
                        </HoldToConfirm>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
};
