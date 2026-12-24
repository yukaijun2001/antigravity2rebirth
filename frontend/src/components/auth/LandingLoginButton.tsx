import { motion, useReducedMotion } from "motion/react";
import { ArrowRight, ShieldCheck } from "lucide-react";
import SmoothButton from "../smoothui/smooth-button";

export function LandingLoginButton({
  open,
  onOpen,
}: {
  open: boolean;
  onOpen: () => void;
}) {
  const shouldReduceMotion = useReducedMotion();

  return (
    <motion.div
      animate={{ opacity: 1, y: 0, scale: 1 }}
      className="fixed right-4 top-4 z-50 sm:right-7 sm:top-6"
      initial={shouldReduceMotion ? false : { opacity: 0, y: -12, scale: 0.94 }}
      transition={
        shouldReduceMotion
          ? { duration: 0 }
          : { type: "spring", stiffness: 360, damping: 24, mass: 0.6 }
      }
    >
      <div className="relative">
        <span
          aria-hidden="true"
          className="pointer-events-none absolute -inset-1.5 rounded-full bg-[radial-gradient(closest-side,rgba(107,154,255,0.55),rgba(55,110,244,0.12)_68%,transparent)] blur-md motion-safe:animate-[auth-cta-pulse_3.4s_ease-in-out_infinite]"
        />
        <SmoothButton
          aria-controls="auth-panel"
          aria-expanded={open}
          className="group/login relative h-10 rounded-full border-white/35 from-[#376ef4] via-[#4f7fff] to-[#6b9aff] px-5 text-[13px] font-semibold tracking-[0.02em] shadow-[0_18px_42px_-16px_rgba(55,110,244,0.95),0_2px_0_rgba(255,255,255,0.28)_inset] sm:h-11 sm:px-6 sm:text-[14px]"
          color="accent"
          data-landing-login=""
          onClick={onOpen}
          shape="pill"
          size="lg"
          suffix={
            <ArrowRight className="size-4 transition-transform duration-300 ease-out group-hover/login:translate-x-1" />
          }
          variant="candy"
        >
          <span className="relative flex size-2 items-center justify-center" aria-hidden="true">
            <span className="absolute inline-flex size-full rounded-full bg-white/75 opacity-70 motion-safe:animate-ping" />
            <span className="relative inline-flex size-1.5 rounded-full bg-white shadow-[0_0_10px_rgba(255,255,255,0.9)]" />
          </span>
          <span>登录</span>
          <ShieldCheck className="hidden size-4 opacity-80 sm:block" strokeWidth={2.1} />
        </SmoothButton>
      </div>
    </motion.div>
  );
}
