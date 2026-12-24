import {
  type ChangeEvent,
  type FormEvent,
  type KeyboardEvent,
  type Ref,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  Eye,
  EyeOff,
  Info,
  KeyRound,
  LockKeyhole,
  ShieldCheck,
  UserRound,
  X,
  type LucideIcon,
} from "lucide-react";
import { cn } from "../../lib/utils";
import type { AuthMode, AuthSubmitHandler } from "./auth-types";
import Badge, { StatusDot } from "../smoothui/badge";
import BorderBeam from "../smoothui/border-beam";
import SmoothButton from "../smoothui/smooth-button";
import Switch from "../smoothui/switch";

interface Feedback {
  id: number;
  kind: "error" | "info" | "success";
  message: string;
}

interface FieldErrors {
  username?: string;
  password?: string;
  confirm?: string;
}

function useNarrowDrawer() {
  const read = () => {
    if (typeof window === "undefined") return false;
    const width = window.innerWidth;
    const height = window.innerHeight;
    return width / height < 1.12 || (width < 560 && height >= 400);
  };
  const [narrow, setNarrow] = useState(read);

  useEffect(() => {
    const sync = () => setNarrow(read());
    window.addEventListener("resize", sync);
    return () => window.removeEventListener("resize", sync);
  }, []);

  return narrow;
}

function AuthField({
  id,
  fieldKey,
  label,
  icon: Icon,
  type,
  value,
  onChange,
  placeholder,
  autoComplete,
  error,
  disabled,
  revealable = false,
  inputRef,
  onEnter,
}: {
  id: string;
  fieldKey: string;
  label: string;
  icon: LucideIcon;
  type: "text" | "password";
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  autoComplete?: string;
  error?: string;
  disabled?: boolean;
  revealable?: boolean;
  inputRef?: Ref<HTMLInputElement>;
  onEnter?: () => void;
}) {
  const [focused, setFocused] = useState(false);
  const [visible, setVisible] = useState(false);
  const errorId = `${id}-error`;
  const actualType = revealable && visible ? "text" : type;

  const handleChange = (event: ChangeEvent<HTMLInputElement>) => {
    onChange(event.target.value);
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter" && onEnter) {
      event.preventDefault();
      onEnter();
    }
  };

  return (
    <div className="group/field relative">
      <div className="mb-2 flex items-center justify-between gap-3">
        <label
          className={cn(
            "font-mono text-[10px] font-semibold uppercase tracking-[0.16em] transition-colors duration-200",
            error
              ? "text-[#c53c4d]"
              : focused
                ? "text-[#376ef4]"
                : "text-[#676b73]"
          )}
          htmlFor={id}
        >
          {label}
        </label>
        <span
          className={cn(
            "size-1.5 rounded-full transition-all duration-300",
            error
              ? "bg-[#d94a5b] shadow-[0_0_0_4px_rgba(217,74,91,0.12)]"
              : focused
                ? "bg-[#376ef4] shadow-[0_0_0_4px_rgba(55,110,244,0.12)]"
                : "bg-[#d9dde5]"
          )}
        />
      </div>

      <motion.div
        animate={{ y: focused ? -1 : 0, scale: focused ? 1.006 : 1 }}
        className="relative"
        transition={{ type: "spring", stiffness: 420, damping: 30, mass: 0.55 }}
      >
        <div
          aria-hidden="true"
          className={cn(
            "pointer-events-none absolute -inset-px rounded-[13px] bg-gradient-to-r from-[#376ef4] via-[#6b9aff] to-[#adcbff] opacity-0 blur-[2px] transition-opacity duration-300",
            focused && !error && "opacity-45"
          )}
        />
        <div
          className={cn(
            "relative flex h-12 items-center gap-3 rounded-xl border bg-white/95 px-3.5 shadow-[0_1px_2px_rgba(12,13,16,0.03),0_12px_28px_-24px_rgba(12,13,16,0.32)] transition-[border-color,box-shadow,background-color] duration-200",
            focused
              ? "border-[#376ef4]/65 bg-white shadow-[0_16px_34px_-24px_rgba(55,110,244,0.72)]"
              : "border-[#dfe3ea] group-hover/field:border-[#c5ccd8]",
            error &&
              "border-[#d94a5b]/80 shadow-[0_0_0_3px_rgba(217,74,91,0.09),0_14px_30px_-24px_rgba(217,74,91,0.45)]"
          )}
        >
          <Icon
            aria-hidden="true"
            className={cn(
              "size-[17px] shrink-0 transition-colors duration-200",
              error
                ? "text-[#c53c4d]"
                : focused
                  ? "text-[#376ef4]"
                  : "text-[#8b9099]"
            )}
          />
          <input
            aria-describedby={error ? errorId : undefined}
            aria-invalid={error ? "true" : undefined}
            autoComplete={autoComplete}
            className="h-full min-w-0 flex-1 bg-transparent text-[14px] font-medium tracking-[-0.01em] text-[#0c0d10] outline-none placeholder:font-normal placeholder:text-[#a3a7af] disabled:cursor-not-allowed disabled:text-[#777b84]"
            data-auth-field={fieldKey}
            disabled={disabled}
            id={id}
            name={id}
            onChange={handleChange}
            onFocus={() => setFocused(true)}
            onBlur={() => setFocused(false)}
            onKeyDown={handleKeyDown}
            placeholder={placeholder}
            ref={inputRef}
            spellCheck={false}
            type={actualType}
            value={value}
          />
          {revealable && (
            <button
              aria-label={visible ? "隐藏密码" : "显示密码"}
              className="grid size-8 shrink-0 place-items-center rounded-lg text-[#8b9099] transition-colors duration-200 hover:bg-[#376ef4]/7 hover:text-[#376ef4] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#376ef4]/35 disabled:pointer-events-none disabled:opacity-50"
              disabled={disabled}
              onClick={() => setVisible((current) => !current)}
              tabIndex={0}
              title={visible ? "隐藏密码" : "显示密码"}
              type="button"
            >
              <AnimatePresence initial={false} mode="wait">
                <motion.span
                  animate={{ opacity: 1, rotate: 0, scale: 1 }}
                  exit={{ opacity: 0, rotate: -30, scale: 0.7 }}
                  initial={{ opacity: 0, rotate: 30, scale: 0.7 }}
                  key={visible ? "visible" : "hidden"}
                  transition={{ duration: 0.14 }}
                >
                  {visible ? (
                    <EyeOff className="size-4" />
                  ) : (
                    <Eye className="size-4" />
                  )}
                </motion.span>
              </AnimatePresence>
            </button>
          )}
        </div>
        <motion.span
          animate={{ opacity: focused ? 1 : 0, scaleX: focused ? 1 : 0.15 }}
          aria-hidden="true"
          className="pointer-events-none absolute bottom-0 left-4 right-4 h-px origin-left bg-gradient-to-r from-[#376ef4] via-[#6b9aff] to-transparent"
          initial={false}
          transition={{ duration: 0.24, ease: [0.22, 1, 0.36, 1] }}
        />
      </motion.div>

      <AnimatePresence initial={false}>
        {error ? (
          <motion.p
            animate={{ height: "auto", opacity: 1, y: 0 }}
            className="flex items-center gap-1.5 overflow-hidden pt-1.5 text-[11px] font-medium text-[#c53c4d]"
            exit={{ height: 0, opacity: 0, y: -4 }}
            id={errorId}
            initial={{ height: 0, opacity: 0, y: -4 }}
            key={error}
            role="alert"
            transition={{ duration: 0.18 }}
          >
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </motion.p>
        ) : null}
      </AnimatePresence>
    </div>
  );
}

export function AuthPanel({
  open,
  mode,
  onClose,
  onSubmit,
}: {
  open: boolean;
  mode: AuthMode;
  onClose: () => void;
  onSubmit: AuthSubmitHandler;
}) {
  const shouldReduceMotion = useReducedMotion();
  const narrow = useNarrowDrawer();
  const panelPercent = narrow ? 85 : 50;
  const asideRef = useRef<HTMLElement>(null);
  const usernameRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);
  const confirmRef = useRef<HTMLInputElement>(null);
  const previousMode = useRef<AuthMode>(mode);
  const restoreFocusRef = useRef<HTMLElement | null>(null);
  const feedbackId = useRef(0);

  const usernameId = useId();
  const passwordId = useId();
  const confirmId = useId();
  const rememberId = useId();

  const [username, setUsername] = useState("");
  const [password, setpassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [remember, setRemember] = useState(true);
  const [focusedField, setFocusedField] = useState<"username" | "password" | "confirm">("username");
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [success, setSuccess] = useState(false);

  const clearFeedback = () => {
    setFeedback(null);
    if (fieldErrors.password) {
      setFieldErrors((current) => ({ ...current, password: undefined }));
    }
  };

  useEffect(() => {
    if (!open) {
      setpassword("");
      setConfirm("");
      setFieldErrors({});
      setFeedback(null);
      setSubmitting(false);
      setSuccess(false);
      const target = restoreFocusRef.current;
      restoreFocusRef.current = null;
      if (target) {
        window.requestAnimationFrame(() => target.focus({ preventScroll: true }));
      }
      return;
    }
    restoreFocusRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    setFieldErrors({});
    setFeedback(null);
    setSubmitting(false);
    setSuccess(false);
    const timer = window.setTimeout(() => {
      if (!window.matchMedia("(pointer: fine)").matches) return;
      if (usernameRef.current?.value) passwordRef.current?.focus();
      else usernameRef.current?.focus();
    }, shouldReduceMotion ? 0 : 320);
    return () => {
      window.clearTimeout(timer);
      document.body.style.overflow = previousOverflow;
    };
  }, [open, shouldReduceMotion]);

  useEffect(() => {
    if (previousMode.current === mode) return;
    previousMode.current = mode;
    setpassword("");
    setConfirm("");
    setFieldErrors({});
    setSubmitting(false);
    setSuccess(false);
  }, [mode]);

  useEffect(() => {
    if (!open) return;
    const onEscape = (event: globalThis.KeyboardEvent) => {
      if (event.key !== "Escape" || submitting) return;
      event.preventDefault();
      onClose();
    };
    window.addEventListener("keydown", onEscape, true);
    return () => window.removeEventListener("keydown", onEscape, true);
  }, [onClose, open, submitting]);

  const handleTabTrap = (event: KeyboardEvent<HTMLElement>) => {
    if (event.key !== "Tab") return;
    const root = asideRef.current;
    if (!root) return;
    const focusables = Array.from(
      root.querySelectorAll<HTMLElement>(
        'button:not([disabled]), input:not([disabled]), [href], [tabindex]:not([tabindex="-1"])'
      )
    ).filter((node) => node.getClientRects().length > 0);
    if (!focusables.length) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  };

  const pushFeedback = (kind: Feedback["kind"], message: string) => {
    feedbackId.current += 1;
    setFeedback({ id: feedbackId.current, kind, message });
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (submitting || success) return;

    const trimmedUsername = username.trim();
    const nextErrors: FieldErrors = {};
    if (!trimmedUsername) nextErrors.username = "请输入管理员账号";
    if (!password) {
      nextErrors.password = mode === "setup" ? "请设置管理员密码" : "请输入登录密码";
    } else if (mode === "setup" && password.length < 8) {
      nextErrors.password = "管理员密码至少需要 8 位";
    }
    if (mode === "setup" && confirm !== password) {
      nextErrors.confirm = "两次输入的密码不一致";
    }

    setFieldErrors(nextErrors);
    setFeedback(null);
    if (Object.keys(nextErrors).length) {
      if (nextErrors.username) usernameRef.current?.focus();
      else if (nextErrors.password) passwordRef.current?.focus();
      else confirmRef.current?.focus();
      return;
    }

    setSubmitting(true);
    let completed = false;
    try {
      const result = await onSubmit({
        mode,
        username: trimmedUsername,
        password,
        password_confirm: confirm,
        remember,
      });
      if (result && result.ok === false) {
        const message =
          result.message ||
          (mode === "setup" ? "管理员初始化失败" : "账号或密码错误");
        setpassword("");
        setConfirm("");
        if (mode === "login" && message.includes("账号或密码错误")) {
          setFieldErrors({password: message});
          window.requestAnimationFrame(() => passwordRef.current?.focus());
        } else {
          pushFeedback("error", message);
        }
        return;
      }
      completed = true;
      setSuccess(true);
      pushFeedback(
        "success",
        mode === "setup" ? "管理员创建成功，正在进入控制台…" : "身份验证成功，正在进入控制台…"
      );
    } catch (error) {
      pushFeedback(
        "error",
        error instanceof Error && error.message
          ? error.message
          : "请求失败，请稍后重试"
      );
    } finally {
      if (!completed) setSubmitting(false);
    }
  };

  const title = mode === "setup" ? "初始化管理员" : "登录控制台";
  const intro =
    mode === "setup"
      ? "首次部署，请创建管理员账号与安全密码。完成后自动进入控制台。"
      : "输入管理员凭据，继续管理账号验活与申诉任务。";
  const kicker =
    mode === "setup" ? "FIRST RUN · SECURE SETUP" : "CONTROL PLANE · SECURE ACCESS";
  const buttonLabel = mode === "setup" ? "创建并进入控制台" : "进入控制台";
  const panelTransition = shouldReduceMotion
    ? { duration: 0.01 }
    : { duration: 0.61, ease: [0.54, 0.02, 0.23, 1] as const };
  const fieldTransition = shouldReduceMotion
    ? { duration: 0.01 }
    : { duration: 0.3, ease: [0.22, 1, 0.36, 1] as const };

  const panel = (
    <AnimatePresence>
      {open ? (
        <div className="pointer-events-none fixed inset-0 z-[100]">
          <motion.div
            animate={{ opacity: 1 }}
            aria-hidden="true"
            className="pointer-events-auto absolute inset-y-0 left-0 bg-[linear-gradient(90deg,rgba(12,13,16,0)_35%,rgba(12,13,16,0.08)_100%)] backdrop-blur-[1px]"
            exit={{ opacity: 0 }}
            initial={{ opacity: 0 }}
            onClick={() => {
              if (!submitting) onClose();
            }}
            style={{ width: `${100 - panelPercent}%` }}
            transition={shouldReduceMotion ? { duration: 0.01 } : { duration: 0.35 }}
          />

          <motion.aside
            animate={{ x: 0 }}
            aria-labelledby="auth-panel-title"
            aria-modal="true"
            data-auth-mode={mode}
            data-auth-panel=""
            className="pointer-events-auto absolute inset-y-0 right-0 flex flex-col overflow-y-auto border-l border-[#dde2ea] bg-[#f9fafb] shadow-[-28px_0_80px_-48px_rgba(23,51,124,0.38)]"
            exit={{ x: "100%" }}
            id="auth-panel"
            initial={{ x: "100%" }}
            onKeyDown={handleTabTrap}
            ref={asideRef}
            role="dialog"
            style={{ width: `${panelPercent}%` }}
            transition={panelTransition}
          >
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-0 overflow-hidden bg-[radial-gradient(44rem_28rem_at_50%_18%,rgba(55,110,244,0.11),transparent_72%)]"
            >
              {!shouldReduceMotion && (
                <>
                  <motion.div
                    animate={{ opacity: [0.65, 1, 0.65], scale: [1, 1.08, 1], x: [0, -18, 0], y: [0, 14, 0] }}
                    className="absolute -right-28 -top-24 size-[420px] rounded-full bg-[radial-gradient(circle_at_center,rgba(107,154,255,0.24),rgba(55,110,244,0.04)_48%,transparent_70%)]"
                    transition={{ duration: 13, ease: "easeInOut", repeat: Infinity }}
                  />
                  <motion.div
                    animate={{ opacity: [0.45, 0.8, 0.45], scale: [1, 1.12, 1], x: [0, 16, 0] }}
                    className="absolute -bottom-32 -left-24 size-[360px] rounded-full bg-[radial-gradient(circle_at_center,rgba(173,203,255,0.38),rgba(107,154,255,0.08)_48%,transparent_72%)]"
                    transition={{ duration: 16, ease: "easeInOut", repeat: Infinity }}
                  />
                </>
              )}
              <div
                className="absolute inset-0 opacity-[0.38] [mask-image:linear-gradient(to_bottom,black,transparent_78%)]"
                style={{
                  backgroundImage:
                    "radial-gradient(rgba(55,110,244,0.26) 0.75px, transparent 0.75px)",
                  backgroundSize: "22px 22px",
                }}
              />
            </div>

            <div className="relative z-10 flex min-h-full flex-col">
              <div className="flex h-16 shrink-0 items-center justify-between gap-4 px-5 sm:px-8">
                <span className="min-w-0 truncate whitespace-nowrap font-mono text-[9px] font-medium uppercase tracking-[0.17em] text-[#777b84]">
                  <span className="sm:hidden">Secure Access</span>
                  <span className="hidden sm:inline">
                    Control Plane <span className="text-[#376ef4]">/</span> Secure Access
                  </span>
                </span>
                <button
                  aria-label="关闭登录面板"
                  className="group inline-flex h-9 shrink-0 items-center gap-2 whitespace-nowrap rounded-full px-3 text-[12px] font-medium text-[#30343b] transition-colors duration-200 hover:bg-white/80 hover:text-[#376ef4] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#376ef4]/35 disabled:pointer-events-none disabled:opacity-50"
                  disabled={submitting}
                  onClick={onClose}
                  type="button"
                >
                  <span>关闭</span>
                  <motion.span
                    className="grid size-7 shrink-0 place-items-center rounded-full border border-[#d8dde6] bg-white/70 shadow-sm"
                    transition={{ type: "spring", stiffness: 320, damping: 22 }}
                    whileHover={shouldReduceMotion ? undefined : { rotate: 90, scale: 1.05 }}
                  >
                    <X className="size-3.5" />
                  </motion.span>
                </button>
              </div>

              <div className="flex flex-1 items-center justify-center px-4 py-5 sm:px-8 sm:py-7">
                <BorderBeam
                  beams={1}
                  borderWidth={1.25}
                  className="w-full max-w-[430px] rounded-[28px]"
                  colorFrom="#adcbff"
                  colorTo="#376ef4"
                  duration={7}
                  pauseOnHover
                  radius={28}
                >
                  <div className="relative overflow-hidden rounded-[28px] border border-white/85 bg-white/80 p-5 shadow-[0_34px_90px_-46px_rgba(33,77,180,0.55),inset_0_1px_0_rgba(255,255,255,0.9)] backdrop-blur-2xl sm:p-8">
                    <div
                      aria-hidden="true"
                      className="pointer-events-none absolute inset-x-10 top-0 h-px bg-gradient-to-r from-transparent via-[#6b9aff]/70 to-transparent"
                    />

                    <div className="relative mx-auto grid size-16 place-items-center">
                      <motion.span
                        animate={shouldReduceMotion ? undefined : { rotate: 360 }}
                        aria-hidden="true"
                        className="absolute -inset-2 rounded-full border border-dashed border-[#376ef4]/25"
                        transition={{ duration: 22, ease: "linear", repeat: Infinity }}
                      />
                      <span
                        aria-hidden="true"
                        className="absolute -inset-4 rounded-full border border-[#6b9aff]/15"
                      />
                      <div className="relative grid size-14 place-items-center rounded-2xl bg-gradient-to-br from-[#376ef4] via-[#4f7fff] to-[#8eb3ff] text-white shadow-[0_18px_34px_-16px_rgba(55,110,244,0.85),inset_0_1px_0_rgba(255,255,255,0.38)] ring-1 ring-white/55">
                        <motion.span
                          animate={shouldReduceMotion ? undefined : { scale: [1, 1.06, 1] }}
                          transition={{ duration: 3.2, ease: "easeInOut", repeat: Infinity }}
                        >
                          <ShieldCheck className="size-7" strokeWidth={1.9} />
                        </motion.span>
                      </div>
                    </div>

                    <div className="mt-4 flex justify-center">
                      <Badge
                        className="gap-2 border-[#376ef4]/12 bg-[#376ef4]/[0.065] px-3 py-1 font-mono text-[9px] font-semibold uppercase tracking-[0.15em] text-[#376ef4]"
                        variant="secondary"
                      >
                        <StatusDot pulse size="sm" status="online" />
                        {mode === "setup" ? "首次部署 · 安全初始化" : "管理员通道 · 加密会话"}
                      </Badge>
                    </div>

                    <AnimatePresence initial={false} mode="wait">
                      <motion.div
                        animate={{ opacity: 1, y: 0 }}
                        className="mt-4 text-center"
                        exit={{ opacity: 0, y: -8 }}
                        initial={{ opacity: 0, y: 10 }}
                        key={mode}
                        transition={fieldTransition}
                      >
                        <span className="font-mono text-[9px] font-semibold uppercase tracking-[0.19em] text-[#376ef4]/80">
                          {kicker}
                        </span>
                        <h1
                          className="mt-2 text-[29px] font-semibold leading-none tracking-[-0.052em] text-[#0c0d10] sm:text-[34px]"
                          id="auth-panel-title"
                        >
                          {title}
                        </h1>
                        <p className="mx-auto mt-3 max-w-[310px] text-[12px] leading-5 text-[#686c74]">
                          {intro}
                        </p>
                      </motion.div>
                    </AnimatePresence>

                    <form className="mt-6" noValidate onSubmit={handleSubmit}>
                      <AuthField
                        autoComplete="username"
                        disabled={submitting || success}
                        fieldKey="username"
                        error={fieldErrors.username}
                        icon={UserRound}
                        id={usernameId}
                        inputRef={usernameRef}
                        label="管理员账号"
                        onChange={(value) => {
                          setUsername(value);
                          setFocusedField("username");
                          if (fieldErrors.username) {
                            setFieldErrors((current) => ({ ...current, username: undefined }));
                          }
                        }}
                        onEnter={() => passwordRef.current?.focus()}
                        placeholder="输入管理员账号"
                        type="text"
                        value={username}
                      />
                      <div className="mt-4">
                        <AuthField
                          autoComplete={
                            mode === "setup" ? "new-password" : "current-password"
                          }
                          disabled={submitting || success}
                          error={fieldErrors.password}
                          fieldKey="password"
                          icon={LockKeyhole}
                          id={passwordId}
                          inputRef={passwordRef}
                          label={mode === "setup" ? "设置管理员密码" : "登录密码"}
                          onChange={(value) => {
                            setpassword(value);
                            setFocusedField("password");
                            clearFeedback();
                          }}
                          onEnter={() => {
                            if (mode === "setup") confirmRef.current?.focus();
                          }}
                          placeholder={mode === "setup" ? "至少 8 位管理员密码" : "输入登录密码"}
                          revealable
                          type="password"
                          value={password}
                        />
                      </div>

                      <AnimatePresence initial={false}>
                        {mode === "setup" ? (
                          <motion.div
                            animate={{ height: "auto", opacity: 1, y: 0 }}
                            className="overflow-hidden"
                            exit={{ height: 0, opacity: 0, y: -8 }}
                            initial={{ height: 0, opacity: 0, y: -8 }}
                            key="confirm-field"
                            transition={fieldTransition}
                          >
                            <div className="pt-4">
                              <AuthField
                                autoComplete="new-password"
                                disabled={submitting || success}
                                error={fieldErrors.confirm}
                                fieldKey="confirm"
                                icon={KeyRound}
                                id={confirmId}
                                inputRef={confirmRef}
                                label="确认密码"
                                onChange={(value) => {
                                  setConfirm(value);
                                  setFocusedField("confirm");
                                  if (fieldErrors.confirm) {
                                    setFieldErrors((current) => ({ ...current, confirm: undefined }));
                                  }
                                }}
                                onEnter={() => {
                                  const form = confirmRef.current?.form;
                                  if (form) form.requestSubmit();
                                }}
                                placeholder="再次输入管理员密码"
                                revealable
                                type="password"
                                value={confirm}
                              />
                            </div>
                          </motion.div>
                        ) : null}
                      </AnimatePresence>

                      <div className="mt-4 flex items-center justify-between gap-3">
                        <label
                          className="flex cursor-pointer select-none items-center gap-2.5 text-[12px] font-medium text-[#555a63]"
                          htmlFor={rememberId}
                        >
                          <Switch
                            aria-label="保持登录"
                            checked={remember}
                            disabled={submitting || success}
                            id={rememberId}
                            name="remember"
                            onCheckedChange={setRemember}
                          />
                          <span>保持登录</span>
                        </label>
                        <span className="inline-flex items-center gap-1.5 font-mono text-[9px] uppercase tracking-[0.08em] text-[#9296a0]">
                          <LockKeyhole className="size-3" />
                          {focusedField === "confirm" ? "确认管理员密码" : "HttpOnly · 加密会话"}
                        </span>
                      </div>

                      <AnimatePresence initial={false}>
                        {feedback ? (
                          <motion.div
                            animate={
                              feedback.kind === "error" && !shouldReduceMotion
                                ? { opacity: 1, x: [0, -5, 5, -3, 3, 0], y: 0 }
                                : { opacity: 1, x: 0, y: 0 }
                            }
                            className={cn(
                              "mt-4 flex items-start gap-2 rounded-xl border px-3 py-2.5 text-[11px] font-medium leading-5",
                              feedback.kind === "error" &&
                                "border-[#e6a2ac] bg-[#fff4f5] text-[#b73547]",
                              feedback.kind === "success" &&
                                "border-[#9ec1ff] bg-[#f2f7ff] text-[#1e51d5]",
                              feedback.kind === "info" &&
                                "border-[#bcd0f7] bg-[#f4f8ff] text-[#315fbb]"
                            )}
                            data-auth-feedback=""
                            data-tone={feedback.kind}
                            exit={{ height: 0, marginTop: 0, opacity: 0, paddingBottom: 0, paddingTop: 0 }}
                            initial={{ height: 0, marginTop: 0, opacity: 0, paddingBottom: 0, paddingTop: 0, y: -4 }}
                            key={feedback.id}
                            role={feedback.kind === "error" ? "alert" : "status"}
                            transition={{ duration: shouldReduceMotion ? 0.01 : 0.24 }}
                          >
                            {feedback.kind === "error" ? (
                              <AlertCircle className="mt-0.5 size-4 shrink-0" />
                            ) : feedback.kind === "success" ? (
                              <CheckCircle2 className="mt-0.5 size-4 shrink-0" />
                            ) : (
                              <Info className="mt-0.5 size-4 shrink-0" />
                            )}
                            <span>{feedback.message}</span>
                          </motion.div>
                        ) : null}
                      </AnimatePresence>

                      <SmoothButton
                        className="mt-5 h-12 w-full rounded-xl px-5 text-[14px] tracking-[-0.005em]"
                        data-auth-submit=""
                        color="accent"
                        disabled={submitting || success}
                        loading={submitting || success}
                        size="lg"
                        suffix={!submitting && !success ? <ArrowRight className="size-4" /> : undefined}
                        type="submit"
                        variant="candy"
                      >
                        {buttonLabel}
                      </SmoothButton>

                      <div className="mt-5 flex flex-wrap items-center justify-center gap-x-2 gap-y-1 font-mono text-[9px] uppercase tracking-[0.12em] text-[#8a8f98]">
                        <span>PBKDF2-SHA256</span>
                        <span className="size-1 rounded-full bg-[#c4c9d1]" />
                        <span>SameSite</span>
                        <span className="size-1 rounded-full bg-[#c4c9d1]" />
                        <span>Session Guard</span>
                      </div>
                    </form>
                  </div>
                </BorderBeam>
              </div>

              <div className="flex shrink-0 items-center justify-between gap-3 px-5 pb-5 font-mono text-[8px] uppercase tracking-[0.08em] text-[#8a8e96] sm:px-8">
                <span>©2026 Antigravity Rebirth</span>
                <span>验活 · 申诉 · 接管</span>
              </div>
            </div>
          </motion.aside>
        </div>
      ) : null}
    </AnimatePresence>
  );

  if (typeof document === "undefined") return null;
  return createPortal(panel, document.body);
}
