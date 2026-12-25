import React, { useState } from "react";
import { MonitorPlay, CheckCircle2, Ban, ExternalLink, RefreshCw } from "lucide-react";
import { api } from "../api/client";
import type { TakeoverSession } from "../types";
import { resolveNoVncUrl } from "../lib/novnc";
import BorderBeam from "./smoothui/border-beam";
import Dialog from "./smoothui/dialog";
import SmoothButton from "./smoothui/smooth-button";
import { toast } from "./smoothui/toast";

interface Props {
  session: TakeoverSession | null;
  onClose: () => void;
  onResolved: () => void;
}

export const NoVncModal: React.FC<Props> = ({ session, onClose, onResolved }) => {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [frameKey, setFrameKey] = useState(0);
  const novncUrl = resolveNoVncUrl(session?.novnc_url);

  const handleResume = async () => {
    if (!session) return;
    setBusy(true);
    setError(null);
    try {
      await api.resumeTakeover(session.id);
      toast.success("已恢复自动化流程，Worker 继续执行中");
      onResolved();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleCancel = async () => {
    if (!session) return;
    setBusy(true);
    setError(null);
    try {
      await api.cancelTakeover(session.id);
      toast.warning("已取消本次人机接管任务");
      onResolved();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      open={session !== null}
      onOpenChange={(next) => {
        if (!next) onClose();
      }}
      title={session ? `人机验证人工接管 · ${session.account_email || `账号 #${session.account_id}`}` : "人机验证人工接管"}
      description={session ? `${session.reason} · 代理: ${session.proxy_masked || "服务器直连"}` : undefined}
      className="sm:max-w-5xl max-h-[94vh] flex flex-col overflow-hidden bg-card border-border rounded-2xl p-5 gap-3"
    >
      {session && (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="inline-flex items-center gap-2 text-xs text-amber-700 dark:text-amber-300 bg-amber-500/12 border border-amber-500/25 px-3 py-1.5 rounded-full">
              <MonitorPlay className="w-3.5 h-3.5" />
              <span>原 Chrome 实例、代理与 Cookie 上下文已锁定保持</span>
            </div>
            {novncUrl && (
              <div className="flex items-center gap-2">
                <SmoothButton
                  type="button"
                  variant="outline"
                  size="xs"
                  onClick={() => setFrameKey((k) => k + 1)}
                >
                  <RefreshCw className="w-3.5 h-3.5" /> 重连画面
                </SmoothButton>
                <a
                  href={novncUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 h-7 px-2.5 text-xs font-medium rounded-sm border border-border bg-card text-foreground hover:bg-primary state-transition"
                >
                  <ExternalLink className="w-3.5 h-3.5" /> 新标签打开 noVNC
                </a>
              </div>
            )}
          </div>

          {error && (
            <div className="px-3.5 py-2 rounded-xl bg-rose-500/12 border border-rose-500/25 text-xs text-rose-700 dark:text-rose-300">
              {error}
            </div>
          )}

          <BorderBeam
            radius={14}
            duration={6}
            colorFrom="#f59e0b"
            colorTo="#6366f1"
            className="flex-1 rounded-xl bg-zinc-950 min-h-[380px] flex items-center justify-center overflow-hidden"
          >
            {novncUrl ? (
              <iframe
                key={frameKey}
                src={novncUrl}
                title={`noVNC-${session.id}`}
                className="w-full h-[60vh] border-0 bg-zinc-950"
              />
            ) : (
              <div className="p-6 text-center max-w-lg text-zinc-200 space-y-3">
                <p className="text-sm font-semibold text-amber-300">当前运行在本机桌面模式（非 Linux Docker Xvfb）</p>
                <p className="text-xs text-zinc-300 leading-relaxed">
                  请直接在本机弹出的有头 Google Chrome 窗口中完成人机验证 / 二次确认（当前共享同一代理与 Cookie 上下文），完成后点击下方“我已完成验证，继续执行”。
                </p>
                {session.screenshot_id && (
                  <img
                    src={`/api/screenshots/${session.screenshot_id}/image`}
                    alt="CAPTCHA gate screenshot"
                    className="mx-auto max-h-64 rounded-xl border border-zinc-700 shadow-lg"
                  />
                )}
              </div>
            )}
          </BorderBeam>

          <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
            <div className="text-xs text-muted-foreground truncate max-w-md mono">
              URL: {session.current_url || "https://accounts.google.com/"}
            </div>
            <div className="flex items-center gap-2">
              <SmoothButton type="button" variant="soft" color="destructive" size="sm" disabled={busy} onClick={handleCancel}>
                <Ban className="w-3.5 h-3.5" /> 取消本次任务
              </SmoothButton>
              <SmoothButton type="button" variant="candy" color="green" size="sm" loading={busy} onClick={handleResume}>
                <CheckCircle2 className="w-3.5 h-3.5" /> 我已完成人机验证 · 继续执行
              </SmoothButton>
            </div>
          </div>
        </>
      )}
    </Dialog>
  );
};
