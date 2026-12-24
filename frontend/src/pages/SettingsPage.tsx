import React, { useEffect, useState } from "react";
import { Save, PlayCircle, CheckCircle2 } from "lucide-react";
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

  useEffect(() => {
    api.getSettings().then(setForm);
  }, []);

  if (!form) {
    return <div className="text-sm text-muted-foreground p-6">加载系统配置中...</div>;
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setNotice(null);
    try {
      const updated = await api.updateSettings(form);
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
            <h3 className="text-base font-semibold text-foreground">全局调度、协议引擎与 noVNC 配置</h3>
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
            <label className="block text-xs font-medium text-foreground mb-1.5">noVNC 对外访问基址（填 Web 控制台对外地址，noVNC 自动复用该端口）</label>
            <input
              type="text"
              value={form.novnc_public_base_url}
              onChange={(e) => setForm({ ...form, novnc_public_base_url: e.target.value })}
              placeholder="http://your-server-ip:10006"
              className="smooth-input mono"
            />
            <p className="text-[11px] text-muted-foreground mt-1">
              服务器部署填 http://服务器IP:10006 或 https://域名；noVNC 会经 /novnc/&lt;端口&gt;/ 同端口代理，无需额外开放 6080-6085。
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
