import { useCallback, useEffect, useRef, useState } from "react";
import { LoaderCircle, RefreshCw, ShieldCheck } from "lucide-react";
import App from "./App";
import { api, ApiError } from "./api/client";
import type { AuthSubmitHandler } from "./components/auth/auth-types";
import { toast } from "./components/smoothui/toast";
import { LandingPage } from "./pages/LandingPage";
import type { AuthStatus } from "./types";

type AppRoute = "landing" | "console";

function routeFromLocation(): AppRoute {
  if (typeof window === "undefined") return "landing";
  const pathname = window.location.pathname.replace(/\/+$/, "") || "/";
  return pathname === "/console" ? "console" : "landing";
}

function messageFromError(error: unknown): string {
  if (error instanceof ApiError) return error.message || "请求失败，请稍后重试";
  if (error instanceof TypeError) return "无法连接登录服务，请检查网络后重试";
  return "请求失败，请稍后重试";
}

function AuthGate({
  error,
  onRetry,
}: {
  error: string | null;
  onRetry: () => void;
}) {
  return (
    <main className="relative grid min-h-dvh place-items-center overflow-hidden bg-[#f9fafb] px-6 text-[#0c0d10]">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(44rem_28rem_at_50%_18%,rgba(55,110,244,0.13),transparent_72%)]"
      />
      <div className="relative w-full max-w-sm rounded-2xl border border-[#dee0e3] bg-white/90 p-7 text-center shadow-[0_24px_80px_-48px_rgba(55,110,244,0.45)] backdrop-blur-xl">
        <div className="mx-auto grid size-12 place-items-center rounded-xl bg-gradient-to-br from-[#376ef4] to-[#6b9aff] text-white shadow-lg shadow-[#376ef4]/20">
          <ShieldCheck className="size-6" />
        </div>
        {error ? (
          <>
            <h1 className="mt-5 text-xl font-semibold tracking-tight">暂时无法验证会话</h1>
            <p className="mt-2 text-sm leading-6 text-[#67696c]">{error}</p>
            <button
              className="mt-5 inline-flex h-10 w-full items-center justify-center gap-2 rounded-lg bg-[#376ef4] px-4 text-sm font-semibold text-white shadow-lg shadow-[#376ef4]/20 transition hover:bg-[#1e51d5] focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-[#376ef4]/25"
              onClick={onRetry}
              type="button"
            >
              <RefreshCw className="size-4" />
              重新连接
            </button>
          </>
        ) : (
          <>
            <LoaderCircle className="mx-auto mt-5 size-5 animate-spin text-[#376ef4]" />
            <p className="mt-3 text-sm font-medium">正在检查管理员会话…</p>
            <p className="mt-1 text-xs text-[#8e929a]">Antigravity Rebirth · Secure Access</p>
          </>
        )}
      </div>
    </main>
  );
}

export default function RootApp() {
  const [route, setRoute] = useState<AppRoute>(routeFromLocation);
  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [authError, setAuthError] = useState<string | null>(null);
  const [loginPrompt, setLoginPrompt] = useState(false);
  const authRequestId = useRef(0);

  const commitRoute = useCallback(
    (destination: "/" | "/console", options?: { replace?: boolean }) => {
      if (typeof window === "undefined") return;
      const method = options?.replace ? "replaceState" : "pushState";
      window.history[method]({}, "", destination);
      setRoute(routeFromLocation());
      window.scrollTo({ top: 0, behavior: "auto" });
    },
    []
  );

  const refreshAuth = useCallback(async (showLoading = false) => {
    const requestId = ++authRequestId.current;
    if (showLoading) {
      setAuthLoading(true);
      setAuthError(null);
    }
    try {
      const status = await api.getAuthStatus();
      if (requestId !== authRequestId.current) return;
      setAuth(status);
      setAuthError(null);
    } catch (error) {
      if (requestId !== authRequestId.current) return;
      setAuthError(messageFromError(error));
    } finally {
      if (requestId === authRequestId.current) setAuthLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshAuth(true);
  }, [refreshAuth]);

  useEffect(() => {
    const syncRoute = () => setRoute(routeFromLocation());
    window.addEventListener("popstate", syncRoute);
    return () => window.removeEventListener("popstate", syncRoute);
  }, []);

  useEffect(() => {
    document.title =
      route === "console"
        ? "Antigravity Rebirth · 控制台"
        : auth?.setup_required
          ? "Antigravity Rebirth · 初始化管理员"
          : "Antigravity Rebirth · 登录";
    if (route !== "console") {
      document.documentElement.classList.remove("dark");
      document.documentElement.style.colorScheme = "light";
    }
  }, [auth?.setup_required, route]);

  const canAccessConsole = Boolean(
    auth &&
      !auth.setup_required &&
      (auth.authenticated || !auth.required)
  );

  useEffect(() => {
    const handleUnauthorized = () => {
      setAuth((current) =>
        current ? { ...current, authenticated: false, username: null } : current
      );
      setLoginPrompt(true);
      commitRoute("/", { replace: true });
    };
    window.addEventListener("ag:unauthorized", handleUnauthorized);
    return () => window.removeEventListener("ag:unauthorized", handleUnauthorized);
  }, [commitRoute]);

  useEffect(() => {
    if (authLoading || authError || !auth) return;
    if (route === "console" && !canAccessConsole) {
      setLoginPrompt(true);
      commitRoute("/", { replace: true });
    }
  }, [auth, authError, authLoading, canAccessConsole, commitRoute, route]);

  const handleAuthSubmit: AuthSubmitHandler = useCallback(
    async (payload) => {
      try {
        if (payload.mode === "setup") {
          if (payload.password !== payload.password_confirm) {
            return { ok: false, message: "两次输入的密码不一致" };
          }
          const status = await api.setupAdmin({
            username: payload.username,
            password: payload.password,
            remember: payload.remember,
          });
          window.setTimeout(() => {
            setLoginPrompt(false);
            setAuth(status);
            commitRoute("/console", { replace: true });
          }, 340);
          return { ok: true, message: "管理员已创建，正在进入控制台…" };
        }

        const status = await api.loginAdmin({
          username: payload.username,
          password: payload.password,
          remember: payload.remember,
        });
        window.setTimeout(() => {
          setLoginPrompt(false);
          setAuth(status);
          commitRoute("/console", { replace: true });
        }, 340);
        return { ok: true, message: "登录成功，正在进入控制台…" };
      } catch (error) {
        if (
          payload.mode === "setup" &&
          error instanceof ApiError &&
          error.status === 409
        ) {
          try {
            setAuth(await api.getAuthStatus());
          } catch {
            // Keep the original setup error visible if the refresh also fails.
          }
          return { ok: false, message: "管理员已初始化，请输入已设置的账号和密码登录" };
        }
        return { ok: false, message: messageFromError(error) };
      }
    },
    [commitRoute]
  );

  const handleLogout = useCallback(async () => {
    try {
      const status = await api.logoutAdmin();
      setAuth(status);
      setLoginPrompt(true);
      commitRoute("/", { replace: true });
    } catch (error) {
      toast.error("退出登录失败", { description: messageFromError(error) });
    }
  }, [commitRoute]);

  if (authLoading || authError || !auth) {
    return (
      <AuthGate
        error={authError}
        onRetry={() => void refreshAuth(true)}
      />
    );
  }

  if (route === "console" && canAccessConsole) {
    return (
      <App
        onHome={() => commitRoute("/")}
        onLogout={handleLogout}
        username={auth.username}
      />
    );
  }

  return (
    <LandingPage
      onSubmit={handleAuthSubmit}
      openOnMount={loginPrompt || (route === "console" && !canAccessConsole)}
      setupRequired={auth.setup_required}
    />
  );
}
