import React, { useEffect, useState } from "react";
import { X, KeyRound, Play, RefreshCw, Save, Camera, ShieldAlert, Chrome } from "lucide-react";
import { api } from "../api/client";
import type { AccountDetail, AccountGroup, ProxyEndpoint, TotpPreview } from "../types";
import { AppealStateBadge, OfficialStateBadge, TaskStatusBadge, formatDateTime } from "./StatusBadge";
import BorderBeam from "./smoothui/border-beam";
import Drawer from "./smoothui/drawer";
import Progress from "./smoothui/progress";
import SmoothButton from "./smoothui/smooth-button";
import { toast } from "./smoothui/toast";
import { Accordion } from "./interior/accordion";
import { CopyButton } from "./interior/copy-button";
import { Lightbox } from "./interior/lightbox";

interface Props {
  accountId: number | null;
  onClose: () => void;
  onUpdated: () => void;
  groups: AccountGroup[];
  proxies: ProxyEndpoint[];
}

export const AccountDetailDrawer: React.FC<Props> = ({ accountId, onClose, onUpdated, groups, proxies }) => {
  const [detail, setDetail] = useState<AccountDetail | null>(null);
  const [totp, setTotp] = useState<TotpPreview | null>(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [previewImg, setPreviewImg] = useState<string | null>(null);

  // Editable fields
  const [newTotp, setNewTotp] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [groupId, setGroupId] = useState("");
  const [proxyId, setProxyId] = useState("");
  const [customProxy, setCustomProxy] = useState("");
  const [recheckHours, setRecheckHours] = useState("");
  const [appealMode, setAppealMode] = useState("");
  const [screenshotPolicy, setScreenshotPolicy] = useState("");
  const [notes, setNotes] = useState("");

  const loadDetail = async (id: number) => {
    setLoading(true);
    try {
      const d = await api.getAccountDetail(id);
      setDetail(d);
      setGroupId(d.account.group_id ? String(d.account.group_id) : "");
      setProxyId(d.account.proxy_id ? String(d.account.proxy_id) : "");
      setRecheckHours(d.account.recheck_interval_hours ? String(d.account.recheck_interval_hours) : "");
      setAppealMode(d.account.appeal_mode || "");
      setScreenshotPolicy(d.account.screenshot_policy || "");
      setNotes(d.account.notes || "");
      if (d.account.has_totp_secret) {
        try {
          setTotp(await api.getAccountTotp(id));
        } catch {
          setTotp(null);
        }
      } else {
        setTotp(null);
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (accountId !== null) {
      setNewTotp("");
      setNewPassword("");
      setCustomProxy("");
      setMsg(null);
      loadDetail(accountId);
    } else {
      setDetail(null);
    }
  }, [accountId]);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (accountId === null) return;
    setSaving(true);
    setMsg(null);
    try {
      await api.updateAccount(accountId, {
        password: newPassword || undefined,
        totp_secret: newTotp || undefined,
        group_id: groupId ? Number(groupId) : undefined,
        clear_group: !groupId,
        proxy_id: proxyId ? Number(proxyId) : undefined,
        clear_proxy: !proxyId,
        custom_proxy_url: customProxy || undefined,
        recheck_interval_hours: recheckHours ? Number(recheckHours) : undefined,
        appeal_mode: appealMode || "",
        screenshot_policy: screenshotPolicy || "",
        notes,
      });
      setNewTotp("");
      setNewPassword("");
      setCustomProxy("");
      setMsg("已保存账号配置");
      toast.success("已保存账号配置");
      await loadDetail(accountId);
      onUpdated();
    } catch (err) {
      const errText = err instanceof Error ? err.message : String(err);
      setMsg(errText);
      toast.error(errText);
    } finally {
      setSaving(false);
    }
  };

  const triggerAction = async (action: "check" | "check_and_appeal" | "appeal_only" | "login_only", forceAppeal = false) => {
    if (accountId === null) return;
    await api.triggerTasks({ account_ids: [accountId], action, force_appeal: forceAppeal });
    setMsg(`已加入任务队列 (${action})`);
    toast.info(`已派发任务 (${action})`);
    onUpdated();
    setTimeout(() => loadDetail(accountId), 1200);
  };

  return (
    <>
      <Drawer
        disablePointerDismissal={previewImg !== null}
        open={accountId !== null}
        onOpenChange={(next) => {
          if (!next) onClose();
        }}
        side="right"
        className="w-full sm:max-w-2xl bg-card border-l border-border p-0"
      >
        <div className="-mx-4 flex h-full max-h-[100dvh] flex-col">
          {/* Drawer header */}
          <div className="flex items-start justify-between gap-3 px-6 py-4 border-b border-border bg-card/90 backdrop-blur">
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h3 className="text-base font-semibold text-foreground mono truncate">
                  {detail?.account.email || (accountId ? `账号 #${accountId}` : "")}
                </h3>
                {detail?.account.email && (
                  <CopyButton
                    className="h-7 gap-1 px-2 text-[11px]"
                    copiedLabel="已复制"
                    label="复制"
                    value={detail.account.email}
                  />
                )}
              </div>
              {detail && (
                <div className="flex flex-wrap gap-1.5 mt-2">
                  <OfficialStateBadge state={detail.account.official_state} />
                  <AppealStateBadge state={detail.account.appeal_state} />
                  <TaskStatusBadge status={detail.account.task_status} />
                </div>
              )}
            </div>
            <SmoothButton type="button" variant="ghost" size="icon-sm" onClick={onClose} aria-label="关闭抽屉">
              <X className="w-4 h-4" />
            </SmoothButton>
          </div>

          <div className="flex-1 overflow-y-auto px-6 py-5 space-y-5">
          {loading && !detail ? (
            <div className="text-sm text-muted-foreground py-8 text-center">加载账号详情中...</div>
          ) : detail ? (
            <>
              {msg && (
                <div className="rounded-xl bg-brand/10 border border-brand/25 px-3.5 py-2.5 text-xs text-brand-ink font-medium">
                  {msg}
                </div>
              )}

              {/* Quick actions */}
              <div className="flex flex-wrap gap-2">
                <SmoothButton
                  type="button"
                  variant="outline"
                  size="xs"
                  onClick={() => triggerAction("check")}
                >
                  <RefreshCw className="w-3.5 h-3.5" /> 立即 HTTP 验活
                </SmoothButton>
                <SmoothButton
                  type="button"
                  variant="candy"
                  color="accent"
                  size="xs"
                  onClick={() => triggerAction("check_and_appeal")}
                >
                  <Play className="w-3.5 h-3.5" /> 验活并自动申诉
                </SmoothButton>
                <SmoothButton
                  type="button"
                  variant="soft"
                  color="amber"
                  size="xs"
                  onClick={() => triggerAction("appeal_only", true)}
                >
                  <ShieldAlert className="w-3.5 h-3.5" /> 强制提交申诉
                </SmoothButton>
                <SmoothButton
                  type="button"
                  variant="outline"
                  size="xs"
                  onClick={() => triggerAction("login_only")}
                >
                  <Chrome className="w-3.5 h-3.5" /> 有头 Chrome 重登
                </SmoothButton>
              </div>

              {/* Live TOTP card */}
              <BorderBeam
                active={Boolean(totp)}
                radius={14}
                duration={6}
                colorFrom="#6366f1"
                colorTo="#10b981"
                className="rounded-xl bg-primary/55 p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <div className="size-8 rounded-lg bg-brand/12 text-brand-ink flex items-center justify-center shrink-0">
                      <KeyRound className="w-4 h-4" />
                    </div>
                    <div className="min-w-0">
                      <div className="text-xs font-semibold text-foreground truncate">
                        Authenticator TOTP {detail.account.has_totp_secret ? `(${detail.account.totp_secret_masked})` : "(未配置)"}
                      </div>
                      <div className="text-[11px] text-muted-foreground mt-0.5">
                        Cookie：{detail.account.session_valid ? `有效 (${formatDateTime(detail.account.session_updated_at)})` : "未登录/已失效"} · 出口 IP：{detail.account.last_egress_ip || "—"}
                      </div>
                    </div>
                  </div>
                  {totp && accountId !== null && (
                    <div className="flex items-center gap-2">
                      <span className="text-xl font-bold tracking-[0.18em] mono text-foreground tabular-nums">
                        {totp.code}
                      </span>
                      <span className="text-xs text-muted-foreground mono tabular-nums">{totp.remaining_seconds}s</span>
                      <CopyButton
                        className="h-7 gap-1 px-2 text-[11px]"
                        copiedLabel="已复制"
                        label="复制"
                        value={totp.code}
                      />
                      <SmoothButton
                        type="button"
                        variant="ghost"
                        size="icon-sm"
                        onClick={() => api.getAccountTotp(accountId).then(setTotp)}
                        title="刷新 6 位动态码"
                        className="size-7"
                      >
                        <RefreshCw className="w-3.5 h-3.5" />
                      </SmoothButton>
                    </div>
                  )}
                </div>
                {totp && (
                  <div className="mt-3">
                    <Progress value={(totp.remaining_seconds / (totp.interval || 30)) * 100} size="sm" />
                  </div>
                )}
              </BorderBeam>

              {/* Config editor */}
              <form onSubmit={handleSave} className="rounded-xl border border-border bg-card p-4 space-y-3">
                <div className="text-xs font-semibold text-foreground">账号凭据、代理与策略覆写</div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs text-muted-foreground mb-1">更新 2FA TOTP Secret</label>
                    <input
                      type="text"
                      value={newTotp}
                      onChange={(e) => setNewTotp(e.target.value)}
                      placeholder="留空保持不变"
                      className="smooth-input mono"
                    />
                  </div>
                  <div>
                    <label className="block text-xs text-muted-foreground mb-1">更新密码</label>
                    <input
                      type="password"
                      value={newPassword}
                      onChange={(e) => setNewPassword(e.target.value)}
                      placeholder="留空保持不变"
                      className="smooth-input"
                    />
                  </div>
                  <div>
                    <label className="block text-xs text-muted-foreground mb-1">分组</label>
                    <select
                      value={groupId}
                      onChange={(e) => setGroupId(e.target.value)}
                      className="smooth-select w-full"
                    >
                      <option value="">不分组</option>
                      {groups.map((g) => (
                        <option key={g.id} value={g.id}>{g.name}</option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="block text-xs text-muted-foreground mb-1">固定代理节点</label>
                    <select
                      value={proxyId}
                      onChange={(e) => setProxyId(e.target.value)}
                      className="smooth-select w-full"
                    >
                      <option value="">无（使用专属代理或服务器出口）</option>
                      {proxies.map((p) => (
                        <option key={p.id} value={p.id}>{p.name} ({p.proxy_url_masked})</option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="block text-xs text-muted-foreground mb-1">复查间隔（小时）</label>
                    <input
                      type="number"
                      min={1}
                      max={720}
                      value={recheckHours}
                      onChange={(e) => setRecheckHours(e.target.value)}
                      placeholder={`当前生效: ${detail.account.effective_recheck_interval_hours}h`}
                      className="smooth-input"
                    />
                  </div>
                  <div>
                    <label className="block text-xs text-muted-foreground mb-1">申诉执行模式</label>
                    <select
                      value={appealMode}
                      onChange={(e) => setAppealMode(e.target.value)}
                      className="smooth-select w-full"
                    >
                      <option value="">沿用默认 ({detail.account.effective_appeal_mode})</option>
                      <option value="browser_hybrid">browser_hybrid (有头提交+真实审核中截图)</option>
                      <option value="http">http (纯 HTTP UA1Goc 提交)</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-xs text-muted-foreground mb-1">截图策略</label>
                    <select
                      value={screenshotPolicy}
                      onChange={(e) => setScreenshotPolicy(e.target.value)}
                      className="smooth-select w-full"
                    >
                      <option value="">沿用默认 ({detail.account.effective_screenshot_policy})</option>
                      <option value="every_check">every_check (每次复查留证)</option>
                      <option value="key_events">key_events (仅申诉/复活/异常留证)</option>
                      <option value="off">off (关闭截图)</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-xs text-muted-foreground mb-1">专属代理 URL（优先于代理池）</label>
                    <input
                      type="text"
                      value={customProxy}
                      onChange={(e) => setCustomProxy(e.target.value)}
                      placeholder={detail.account.custom_proxy_masked || "留空不变"}
                      className="smooth-input mono"
                    />
                  </div>
                </div>
                <div>
                  <label className="block text-xs text-muted-foreground mb-1">备注</label>
                  <input
                    type="text"
                    value={notes}
                    onChange={(e) => setNotes(e.target.value)}
                    className="smooth-input"
                  />
                </div>
                <div className="flex justify-end">
                  <SmoothButton type="submit" variant="solid" color="neutral" size="xs" loading={saving}>
                    <Save className="w-3.5 h-3.5" /> 保存配置
                  </SmoothButton>
                </div>
              </form>

              {/* Screenshot evidence */}
              <div>
                <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground mb-2">
                  <Camera className="w-4 h-4 text-muted-foreground" /> 截图留证 ({detail.screenshots.length})
                </div>
                {detail.screenshots.length === 0 ? (
                  <div className="text-xs text-muted-foreground border border-dashed border-border rounded-xl p-4 text-center">
                    暂无截图证据
                  </div>
                ) : (
                  <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5">
                    {detail.screenshots.map((s) => (
                      <button
                        key={s.id}
                        type="button"
                        onClick={() => setPreviewImg(s.url)}
                        className="group text-left rounded-xl border border-border bg-card overflow-hidden hover:border-brand transition shadow-xs"
                      >
                        <img src={s.url} alt={s.event_type} className="w-full h-24 object-cover bg-muted group-hover:scale-[1.03] transition-transform duration-200" />
                        <div className="p-2">
                          <div className="text-[11px] font-medium text-foreground truncate">{s.event_type}</div>
                          <div className="text-[10px] text-muted-foreground">{formatDateTime(s.created_at)}</div>
                        </div>
                      </button>
                    ))}
                  </div>
                )}
              </div>

              {/* Appeal events */}
              <div>
                <div className="text-xs font-semibold text-foreground mb-2">申诉回执历史 (UA1Goc · {detail.appeals.length})</div>
                {detail.appeals.length === 0 ? (
                  <div className="text-xs text-muted-foreground">暂无申诉提交记录</div>
                ) : (
                  <div className="space-y-2">
                    {detail.appeals.map((ap) => (
                      <div key={ap.id} className="rounded-xl border border-border bg-primary/40 p-2.5 text-xs flex flex-wrap justify-between gap-2">
                        <div>
                          <span className="font-medium text-foreground">outcome={ap.outcome_raw ?? "?"} ({ap.outcome_ui})</span>
                          <span className="text-muted-foreground mx-1.5">·</span>
                          <span className="text-muted-foreground">{ap.mode}</span>
                          {ap.egress_ip && <span className="text-muted-foreground ml-2 mono">IP: {ap.egress_ip}</span>}
                        </div>
                        <div className="text-muted-foreground">{formatDateTime(ap.requested_at)}</div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Recent runs */}
              <div>
                <div className="text-xs font-semibold text-foreground mb-2">最近执行日志 ({detail.runs.length})</div>
                {detail.runs.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-border p-4 text-center text-xs text-muted-foreground">
                    暂无执行日志
                  </div>
                ) : (
                  <Accordion
                    defaultOpen={detail.runs[0] ? [String(detail.runs[0].id)] : []}
                    items={detail.runs.map((r) => ({
                      id: String(r.id),
                      title: (
                        <span className="inline-flex items-center gap-2">
                          <span className="font-medium">{r.run_type}</span>
                          <span className="text-muted-foreground">({r.engine})</span>
                          <span
                            className={
                              r.status === "SUCCEEDED"
                                ? "font-medium text-emerald-600 dark:text-emerald-400"
                                : r.status === "FAILED"
                                  ? "font-medium text-rose-600 dark:text-rose-400"
                                  : "font-medium text-amber-600 dark:text-amber-400"
                            }
                          >
                            {r.status}
                          </span>
                        </span>
                      ),
                      meta: formatDateTime(r.started_at),
                      content: (
                        <div className="space-y-2">
                          {r.error_message && (
                            <div className="mono text-rose-600 dark:text-rose-400">
                              {r.error_code}: {r.error_message}
                            </div>
                          )}
                          {r.log_lines && (
                            <pre className="overflow-x-auto whitespace-pre-wrap rounded-lg bg-zinc-950 p-2.5 text-[11px] text-zinc-200 mono">
                              {r.log_lines}
                            </pre>
                          )}
                          {!r.error_message && !r.log_lines && (
                            <span className="text-muted-foreground">本次执行未产生额外输出。</span>
                          )}
                        </div>
                      ),
                    }))}
                    maxPanelHeight={320}
                  />
                )}
              </div>
            </>
          ) : null}
          </div>
        </div>
      </Drawer>

      <Lightbox
        alt="证据截图预览"
        caption="滚轮缩放 · 拖拽平移 · Esc 退出"
        onClose={() => setPreviewImg(null)}
        open={previewImg !== null}
        src={previewImg ?? ""}
      />
    </>
  );
};
