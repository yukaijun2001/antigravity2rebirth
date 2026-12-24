import { useEffect, useMemo, useRef, useState } from "react";
import { AuthPanel } from "../components/auth/AuthPanel";
import { LandingLoginButton } from "../components/auth/LandingLoginButton";
import type { AuthSubmitHandler } from "../components/auth/auth-types";
import { NavSidePush } from "../components/nav-side-push/NavSidePush";

const LOGIN_LABELS = { Login: "登录控制台" };
const FALLBACK_HEIGHT = 660;

function getViewportHeight() {
  if (typeof window === "undefined") return FALLBACK_HEIGHT;
  return Math.max(320, Math.round(window.innerHeight));
}

export function LandingPage({
  setupRequired,
  openOnMount = false,
  onSubmit,
}: {
  setupRequired: boolean;
  openOnMount?: boolean;
  onSubmit: AuthSubmitHandler;
}) {
  const stageHost = useRef<HTMLDivElement>(null);
  const [stageHeight, setStageHeight] = useState(getViewportHeight);
  const [panelOpen, setPanelOpen] = useState(setupRequired || openOnMount);

  useEffect(() => {
    const host = stageHost.current;
    if (!host) return;
    const syncHeight = () => {
      const next = Math.max(320, Math.round(host.getBoundingClientRect().height));
      setStageHeight((current) => (current === next ? current : next));
    };
    syncHeight();
    const observer = new ResizeObserver(syncHeight);
    observer.observe(host);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (setupRequired || openOnMount) setPanelOpen(true);
  }, [openOnMount, setupRequired]);

  const options = useMemo(
    () => ({
      height: stageHeight,
      labels: LOGIN_LABELS,
      open: panelOpen,
      onOpenChange: setPanelOpen,
    }),
    [panelOpen, stageHeight]
  );

  return (
    <div className="landing-stage" ref={stageHost}>
      <NavSidePush
        className="h-full w-full"
        initialOpen={panelOpen}
        options={options}
      />
      <LandingLoginButton onOpen={() => setPanelOpen(true)} open={panelOpen} />
      <AuthPanel
        mode={setupRequired ? "setup" : "login"}
        onClose={() => setPanelOpen(false)}
        onSubmit={onSubmit}
        open={panelOpen}
      />
    </div>
  );
}
