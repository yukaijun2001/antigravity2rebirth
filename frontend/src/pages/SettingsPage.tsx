import React, { useEffect, useState } from "react";
import {
  CheckCircle2,
  ExternalLink,
  Eye,
  EyeOff,
  KeyRound,
  PlayCircle,
  Save,
  ShieldCheck,
} from "lucide-react";
import { motion } from "motion/react";
import { api } from "../api/client";
import { spring } from "../lib/springs";
import type { SystemSettings } from "../types";
import SmoothButton from "../components/smoothui/smooth-button";
import Switch from "../components/smoothui/switch";
import { toast } from "../components/smoothui/toast";
import { ResourceCapacityPanel } from "../components/ResourceCapacityPanel";

interface Props {
  onSaved: () => void;
}

export const SettingsPage: React.FC<Props> = ({ onSaved }) => {
  const [form, setForm] = useState<SystemSettings | null>(null);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [resourceRefreshKey, setResourceRefreshKey] = useState(0);
  const [showCaptchaKey, setShowCaptchaKey] = useState(false);

  useEffect(() => {
    api.getSettings().then(setForm);
  }, []);

  if (!form) {
    return <div className="text-sm text-muted-foreground p-6">加载系统配置中...</div>;
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setNotice(null);
    const normalized: SystemSettings = {
      ...form,
      captcha_solver_api_key: form.captcha_solver_api_key.trim(),
    };
    if (normalized.captcha_solver_enabled && !normalized.captcha_solver_api_key) {
      const message = "启用自动打码前，请先填写 nocaptcha.io User-Token。";
      setNotice(message);
      toast.error(message);
      return;
    }
    setSaving(true);
    try {
      const updated = await api.updateSettings(normalized);
      setForm(updated);
      setNotice("全局配置已保存并立即生效");
      toast.success("全局调度配置已保存并生效");
      setResourceRefreshKey((value) => value + 1);
      onSaved();
    } finally {
      setSaving(false);
    }
  };

  const handleRunScheduler = async () => {
    const res = await api.runSchedulerNow();
    const text = `调度器已立即扫描：本次派发 ${res.dispatched_count} 个到期账号`;
    setNotice(text);
    toast.info(text);
    onSaved();
  };

  return (
    <div className="max-w-5xl space-y-5">
      {notice && (
        <motion.div
          initial={{ opacity: 0, y: -6 }}
          animate={{ opacity: 1, y: 0 }}
          transition={spring.moderate}
          className="flex items-center gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/12 px-4 py-2.5 text-xs font-medium text-emerald-700 dark:text-emerald-300"
        >
          <CheckCircle2 className="w-4 h-4" /> {notice}
        </motion.div>
      )}

      <form onSubmit={handleSubmit} className="rounded-2xl bg-card border border-border p-6 space-y-5 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-4">
          <div>
            <h3 className="text-base font-semibold text-foreground">全局调度、验活引擎、人机验证与 noVNC 配置</h3>
            <p className="text-xs text-muted-foreground mt-0.5">
              账号级与分组级未单独覆写时，自动继承以下全局策略。
            </p>
          </div>
          <SmoothButton type="button" variant="soft" color="accent" size="xs" onClick={handleRunScheduler}>
            <PlayCircle className="w-3.5 h-3.5" /> 立即触发一轮定时扫描
          </SmoothButton>
        </div>

        <ResourceCapacityPanel
          form={form}
          onChange={(patch) =>
            setForm((current) => (current ? { ...current, ...patch } : current))
          }
          refreshKey={resourceRefreshKey}
        />

        <motion.section
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={spring.moderate}
          className="relative overflow-hidden rounded-2xl border border-border bg-primary/35 p-4"
        >
          <div className="pointer-events-none absolute -right-12 -top-16 h-40 w-40 rounded-full bg-emerald-400/10 blur-3xl" />
          <div className="relative flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
            <div className="flex min-w-0 items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-emerald-500/15 text-emerald-600 ring-1 ring-emerald-500/20 dark:text-emerald-300">
                <ShieldCheck className="h-5 w-5" />
              </div>
              <div>
                <h4 className="text-sm font-semibold text-foreground">人机验证自动打码</h4>
                <p className="mt-0.5 max-w-2xl text-[11px] leading-relaxed text-muted-foreground">
                  接入 nocaptcha.io reCAPTCHA：自动提交 sitekey 并把 Token 注入当前有头 Chrome。
                  关闭或打码失败时，自动回退到原来的 noVNC 人工接管。
                </p>
              </div>
            </div>
            <div className="flex shrink-0 items-center gap-2 self-start">
              <span className={form.captcha_solver_enabled ? "text-xs font-medium text-emerald-600 dark:text-emerald-300" : "text-xs text-muted-foreground"}>
                {form.captcha_solver_enabled ? "已启用" : "已关闭 · 人工接管"}
              </span>
              <Switch
                checked={form.captcha_solver_enabled}
                onCheckedChange={(checked) => setForm({ ...form, captcha_solver_enabled: checked })}
              />
            </div>
          </div>

          <div className="relative mt-4 grid grid-cols-1 gap-3 sm:grid-cols-[minmax(0,1fr)_180px]">
            <div>
              <label className="mb-1.5 flex items-center gap-1.5 text-xs font-medium text-foreground">
                <KeyRound className="h-3.5 w-3.5 text-muted-foreground" />
                nocaptcha.io User-Token
              </label>
              <div className="relative">
                <input
                  type={showCaptchaKey ? "text" : "password"}
                  value={form.captcha_solver_api_key}
                  onChange={(e) => setForm({ ...form, captcha_solver_api_key: e.target.value })}
                  placeholder="粘贴用户中心获取的 User-Token"
                  autoComplete="off"
                  spellCheck={false}
                  className="smooth-input mono pr-10"
                />
                <button
                  type="button"
                  onClick={() => setShowCaptchaKey((visible) => !visible)}
                  aria-label={showCaptchaKey ? "隐藏 User-Token" : "显示 User-Token"}
                  title={showCaptchaKey ? "隐藏 User-Token" : "显示 User-Token"}
                  className="absolute inset-y-0 right-0 flex w-10 items-center justify-center rounded-r-xl text-muted-foreground transition-colors hover:text-foreground"
                >
                  {showCaptchaKey ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </div>
            <div>
              <label className="mb-1.5 block text-xs font-medium text-foreground">打码请求超时（秒）</label>
              <input
                type="number"
                min={10}
                max={600}
                value={form.captcha_solver_timeout_seconds}
                onChange={(e) =>
                  setForm({ ...form, captcha_solver_timeout_seconds: Number(e.target.value) })
                }
                className="smooth-input"
              />
            </div>
          </div>

          <div className="relative mt-3 flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted-foreground">
            <span>账号配置了代理时，打码请求会自动复用该账号代理；未配置则使用 nocaptcha.io 默认出口。</span>
            <a
              href="https://www.nocaptcha.io/docs/recaptcha"
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 font-medium text-emerald-600 transition-colors hover:text-emerald-500 dark:text-emerald-300"
            >
              nocaptcha.io 接入文档 <ExternalLink className="h-3 w-3" />
            </a>
          </div>
        </motion.section>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label className="block text-xs font-medium text-foreground mb-1.5">默认定时复查间隔（小时）</label>
            <input
              type="number"
              min={1}
              max={720}
              value={form.default_recheck_interval_hours}
              onChange={(e) => setForm({ ...form, default_recheck_interval_hours: Number(e.target.value) })}
              className="smooth-input"
            />
            <p className="text-[11px] text-muted-foreground mt-1">默认 24 小时，支持按全局 / 分组 / 单账号灵活调整</p>
          </div>

          <div>
            <label className="block text-xs font-medium text-foreground mb-1.5">默认重复申诉冷静期（小时）</label>
            <input
              type="number"
              min={1}
              max={720}
              value={form.default_appeal_cooldown_hours}
              onChange={(e) => setForm({ ...form, default_appeal_cooldown_hours: Number(e.target.value) })}
              className="smooth-input"
            />
            <p className="text-[11px] text-muted-foreground mt-1">因官网刷新后仍显示申诉表，冷静期用于防止误重复提交</p>
          </div>

          <div>
            <label className="block text-xs font-medium text-foreground mb-1.5">默认截图留证策略</label>
            <select
              value={form.default_screenshot_policy}
              onChange={(e) => setForm({ ...form, default_screenshot_policy: e.target.value })}
              className="smooth-select w-full"
            >
              <option value="every_check">every_check · 每次定时复查留证</option>
              <option value="key_events">key_events · 仅申诉成功 / 复活 / CAPTCHA 留证</option>
              <option value="off">off · 关闭截图</option>
            </select>
          </div>

          <div>
            <label className="block text-xs font-medium text-foreground mb-1.5">默认申诉执行模式</label>
            <select
              value={form.default_appeal_mode}
              onChange={(e) => setForm({ ...form, default_appeal_mode: e.target.value })}
              className="smooth-select w-full"
            >
              <option value="browser_hybrid">browser_hybrid · 有头 Chrome 提交并截取真实审核中页面（推荐）</option>
              <option value="http">http · 纯 HTTP 直接 POST UA1Goc（无前端临时审核截图）</option>
            </select>
          </div>

          <div>
            <label className="block text-xs font-medium text-foreground mb-1.5">HTTP 验活并发数</label>
            <input
              type="number"
              min={1}
              max={200}
              value={form.http_concurrency}
              onChange={(e) => setForm({ ...form, http_concurrency: Number(e.target.value) })}
              className="smooth-input"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-foreground mb-1.5">有头 Chrome 并发上限</label>
            <input
              type="number"
              min={1}
              max={20}
              value={form.browser_concurrency}
              onChange={(e) => setForm({ ...form, browser_concurrency: Number(e.target.value) })}
              className="smooth-input"
            />
          </div>

          <div className="sm:col-span-2">
            <label className="block text-xs font-medium text-foreground mb-1.5">全局默认出口代理（可选，留空走服务器默认出口 IP）</label>
            <input
              type="text"
              value={form.default_proxy_url}
              onChange={(e) => setForm({ ...form, default_proxy_url: e.target.value })}
              placeholder="例如: http://127.0.0.1:7890"
              className="smooth-input mono"
            />
          </div>

          <div className="sm:col-span-2">
            <label className="block text-xs font-medium text-foreground mb-1.5">noVNC 对外访问基址（可选，单端口代理会自动沿用当前访问域名）</label>
            <input
              type="text"
              value={form.novnc_public_base_url}
              onChange={(e) => setForm({ ...form, novnc_public_base_url: e.target.value })}
              placeholder="http://your-server-ip:10006"
              className="smooth-input mono"
            />
            <p className="text-[11px] text-muted-foreground mt-1">
              留默认即可：浏览器会通过当前控制台的域名或 IP 访问 /novnc/&lt;端口&gt;/，无需额外开放 6080-6085；仅在子路径部署或直连 6080-6085 时才需修改。
            </p>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 rounded-xl border border-border bg-primary/50 p-4">
          <label className="flex items-center justify-between gap-3 cursor-pointer text-xs text-foreground">
            <span>开启后台自动定时复查调度器</span>
            <Switch
              checked={form.scheduler_enabled}
              onCheckedChange={(checked) => setForm({ ...form, scheduler_enabled: checked })}
            />
          </label>
          <label className="flex items-center justify-between gap-3 cursor-pointer text-xs text-foreground">
            <span>Suspended 且过冷却期时自动申诉</span>
            <Switch
              checked={form.default_auto_appeal}
              onCheckedChange={(checked) => setForm({ ...form, default_auto_appeal: checked })}
            />
          </label>
        </div>

        <div className="flex justify-end pt-2">
          <SmoothButton type="submit" variant="candy" color="accent" size="sm" loading={saving}>
            <Save className="w-4 h-4" /> 保存全局配置
          </SmoothButton>
        </div>
      </form>
    </div>
  );
};
