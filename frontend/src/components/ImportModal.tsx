import React, { useState } from "react";
import { Upload, UserPlus, KeyRound, CheckCircle2, AlertCircle } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { api } from "../api/client";
import { spring } from "../lib/springs";
import type { AccountGroup, ProxyEndpoint, TotpPreview } from "../types";
import BorderBeam from "./smoothui/border-beam";
import ButtonCopy from "./smoothui/button-copy";
import Dialog from "./smoothui/dialog";
import Progress from "./smoothui/progress";
import SmoothButton from "./smoothui/smooth-button";
import Switch from "./smoothui/switch";
import { TabsList, TabsRoot, TabsTab } from "./smoothui/tabs";
import { toast } from "./smoothui/toast";

interface Props {
  open: boolean;
  onClose: () => void;
  onImported: () => void;
  groups: AccountGroup[];
  proxies: ProxyEndpoint[];
}

export const ImportModal: React.FC<Props> = ({ open, onClose, onImported, groups, proxies }) => {
  const [tab, setTab] = useState<"batch" | "single" | "totp">("batch");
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
  const [calcResult, setCalcResult] = useState<TotpPreview | null>(null);

  const [submitting, setSubmitting] = useState(false);
  const [message, setMessage] = useState<{ type: "ok" | "err"; text: string } | null>(null);
  const [importErrors, setImportErrors] = useState<Array<Record<string, unknown>>>([]);

  const handleBatchSubmit = async (e: React.FormEvent) => {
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
      setMessage({ type: "err", text: err instanceof Error ? err.message : String(err) });
    } finally {
      setSubmitting(false);
    }
  };

  const handleSingleSubmit = async (e: React.FormEvent) => {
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
      setMessage({ type: "err", text: err instanceof Error ? err.message : String(err) });
    } finally {
      setSubmitting(false);
    }
  };

  const handleCalcTotp = async () => {
    setMessage(null);
    try {
      const res = await api.previewTotp(calcSecret);
      setCalcResult(res);
    } catch (err) {
      setCalcResult(null);
      setMessage({ type: "err", text: err instanceof Error ? err.message : String(err) });
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) onClose();
      }}
      title="导入账号 / 本地 TOTP 验证"
      description="支持 邮箱----密码、邮箱----密码----2FA Secret、CSV 与 JSON 格式"
      className="sm:max-w-2xl max-h-[90vh] flex flex-col overflow-hidden bg-card border-border rounded-2xl p-6 gap-4"
    >
      <TabsRoot
        value={tab}
        onValueChange={(v) => {
          setTab(v as "batch" | "single" | "totp");
          setMessage(null);
        }}
      >
        <TabsList variant="segment" className="bg-muted/80 p-1 rounded-xl">
          <TabsTab value="batch" className="py-2 text-xs">
            <Upload className="w-3.5 h-3.5" /> 批量导入
          </TabsTab>
          <TabsTab value="single" className="py-2 text-xs">
            <UserPlus className="w-3.5 h-3.5" /> 单个添加
          </TabsTab>
          <TabsTab value="totp" className="py-2 text-xs">
            <KeyRound className="w-3.5 h-3.5" /> TOTP 动态码校验器
          </TabsTab>
        </TabsList>
      </TabsRoot>

      <div className="overflow-y-auto pr-0.5 space-y-4 max-h-[62vh]">
        <AnimatePresence mode="wait">
          {message && (
            <motion.div
              key={message.text}
              initial={{ opacity: 0, y: -6 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -4 }}
              transition={spring.moderate}
              className={`flex items-start gap-2 rounded-xl p-3 text-xs border ${
                message.type === "ok"
                  ? "bg-emerald-500/10 border-emerald-500/25 text-emerald-700 dark:text-emerald-300"
                  : "bg-rose-500/10 border-rose-500/25 text-rose-700 dark:text-rose-300"
              }`}
            >
              {message.type === "ok" ? (
                <CheckCircle2 className="w-4 h-4 mt-0.5 shrink-0" />
              ) : (
                <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
              )}
              <span>{message.text}</span>
            </motion.div>
          )}
        </AnimatePresence>

        <AnimatePresence mode="wait">
          {tab === "batch" && (
            <motion.form
              key="batch"
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -6 }}
              transition={spring.moderate}
              onSubmit={handleBatchSubmit}
              className="space-y-4"
            >
              <div>
                <label className="block text-xs font-medium text-foreground mb-1.5">
                  批量文本（每行一个账号，或粘贴 CSV / JSON）
                </label>
                <textarea
                  rows={7}
                  required
                  value={rawText}
                  onChange={(e) => setRawText(e.target.value)}
                  placeholder={"example1@gmail.com----Password123----JBSWY3DPEHPK3PXP\nexample2@gmail.com----Password456"}
                  className="smooth-input mono leading-relaxed"
                />
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block text-xs font-medium text-muted-foreground mb-1">分隔符</label>
                  <input
                    type="text"
                    value={delimiter}
                    onChange={(e) => setDelimiter(e.target.value)}
                    className="smooth-input mono"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-muted-foreground mb-1">归属分组</label>
                  <select
                    value={groupId}
                    onChange={(e) => setGroupId(e.target.value)}
                    className="smooth-select w-full"
                  >
                    <option value="">默认（不分组）</option>
                    {groups.map((g) => (
                      <option key={g.id} value={g.id}>
                        {g.name}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-muted-foreground mb-1">复查间隔（小时，可空）</label>
                  <input
                    type="number"
                    min={1}
                    max={720}
                    placeholder="沿用分组/全局(24h)"
                    value={recheckHours}
                    onChange={(e) => setRecheckHours(e.target.value)}
                    className="smooth-input"
                  />
                </div>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 rounded-xl border border-border bg-primary/50 p-3">
                <label className="flex items-center justify-between gap-3 cursor-pointer text-xs text-foreground">
                  <span>自动分配粘性代理</span>
                  <Switch checked={autoAssignProxy} onCheckedChange={setAutoAssignProxy} />
                </label>
                <label className="flex items-center justify-between gap-3 cursor-pointer text-xs text-foreground">
                  <span>已存在邮箱覆盖凭据</span>
                  <Switch checked={overwriteExisting} onCheckedChange={setOverwriteExisting} />
                </label>
              </div>

              {importErrors.length > 0 && (
                <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 max-h-32 overflow-y-auto text-xs space-y-1">
                  <div className="font-medium text-amber-800 dark:text-amber-300">异常行明细：</div>
                  {importErrors.map((er, i) => (
                    <div key={i} className="text-amber-700 dark:text-amber-200 mono">
                      第 {String(er.line ?? "?")} 行: {String(er.error ?? "解析失败")}
                    </div>
                  ))}
                </div>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <SmoothButton type="button" variant="outline" size="sm" onClick={onClose}>
                  关闭
                </SmoothButton>
                <SmoothButton type="submit" variant="candy" color="accent" size="sm" loading={submitting}>
                  开始批量导入
                </SmoothButton>
              </div>
            </motion.form>
          )}

          {tab === "single" && (
            <motion.form
              key="single"
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -6 }}
              transition={spring.moderate}
              onSubmit={handleSingleSubmit}
              className="space-y-3"
            >
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-muted-foreground mb-1">Google 邮箱 *</label>
                  <input
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="user@gmail.com"
                    className="smooth-input"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-muted-foreground mb-1">密码 *</label>
                  <input
                    type="password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="smooth-input"
                  />
                </div>
              </div>
              <div>
                <label className="block text-xs font-medium text-muted-foreground mb-1">
                  2FA Authenticator TOTP Secret（Base32，可选）
                </label>
                <input
                  type="text"
                  value={totpSecret}
                  onChange={(e) => setTotpSecret(e.target.value)}
                  placeholder="例如: JBSWY3DPEHPK3PXP（平台本地实时计算 6 位动态码）"
                  className="smooth-input mono"
                />
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-muted-foreground mb-1">绑定代理池节点</label>
                  <select
                    value={proxyId}
                    onChange={(e) => setProxyId(e.target.value)}
                    className="smooth-select w-full"
                  >
                    <option value="">不绑定（使用服务器出口或全局代理）</option>
                    {proxies.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name} ({p.bound_accounts}/{p.max_accounts})
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-muted-foreground mb-1">或填写专属代理 URL</label>
                  <input
                    type="text"
                    value={customProxy}
                    onChange={(e) => setCustomProxy(e.target.value)}
                    placeholder="http://user:pass@ip:port 或 socks5://..."
                    className="smooth-input mono"
                  />
                </div>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-muted-foreground mb-1">分组</label>
                  <select
                    value={groupId}
                    onChange={(e) => setGroupId(e.target.value)}
                    className="smooth-select w-full"
                  >
                    <option value="">默认（不分组）</option>
                    {groups.map((g) => (
                      <option key={g.id} value={g.id}>
                        {g.name}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-muted-foreground mb-1">备注</label>
                  <input
                    type="text"
                    value={notes}
                    onChange={(e) => setNotes(e.target.value)}
                    className="smooth-input"
                  />
                </div>
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <SmoothButton type="button" variant="outline" size="sm" onClick={onClose}>
                  关闭
                </SmoothButton>
                <SmoothButton type="submit" variant="candy" color="accent" size="sm" loading={submitting}>
                  添加账号
                </SmoothButton>
              </div>
            </motion.form>
          )}

          {tab === "totp" && (
            <motion.div
              key="totp"
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -6 }}
              transition={spring.moderate}
              className="space-y-4"
            >
              <p className="text-xs text-muted-foreground">
                与 2fa.vip 相同的标准 TOTP (RFC 6238 / 30 秒 / 6 位) 算法，完全在本地后端计算，不外发密钥。
              </p>
              <div className="flex gap-2">
                <input
                  type="text"
                  value={calcSecret}
                  onChange={(e) => setCalcSecret(e.target.value)}
                  placeholder="粘贴 Base32 TOTP Secret..."
                  className="smooth-input flex-1 mono"
                />
                <SmoothButton type="button" variant="candy" color="accent" size="sm" onClick={handleCalcTotp}>
                  计算 6 位码
                </SmoothButton>
              </div>
              {calcResult && (
                <BorderBeam
                  radius={14}
                  duration={5}
                  colorFrom="#6366f1"
                  colorTo="#a855f7"
                  className="rounded-xl bg-primary/60 p-4"
                >
                  <div className="flex items-center justify-between gap-4">
                    <div>
                      <div className="text-xs text-brand-ink font-medium">当前 6 位动态验证码</div>
                      <div className="text-3xl font-bold tracking-[0.22em] text-foreground mono mt-1">
                        {calcResult.code}
                      </div>
                    </div>
                    <div className="flex items-center gap-3">
                      <div className="text-right text-xs text-muted-foreground">
                        <div>剩余有效</div>
                        <div className="text-lg font-semibold text-foreground mono tabular-nums">
                          {calcResult.remaining_seconds}s
                        </div>
                      </div>
                      <ButtonCopy
                        text={calcResult.code}
                        aria-label="复制 6 位动态码"
                        className="size-9 rounded-lg border border-border bg-card text-foreground hover:bg-primary"
                      />
                    </div>
                  </div>
                  <div className="mt-3">
                    <Progress value={(calcResult.remaining_seconds / (calcResult.interval || 30)) * 100} size="sm" />
                  </div>
                </BorderBeam>
              )}
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </Dialog>
  );
};
