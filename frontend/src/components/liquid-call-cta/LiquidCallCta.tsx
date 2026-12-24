"use client";
import { useEffect, useRef } from "react";
import { mountLiquidCallCta, type LiquidCallCtaOptions } from "./LiquidCallCtaEngine.js";
import type { MotionController } from "./motion-runtime";

export function LiquidCallCta({ options, className }: { options?: LiquidCallCtaOptions; className?: string }) {
  const host = useRef<HTMLDivElement>(null);
  const controller = useRef<MotionController | null>(null);
  useEffect(() => {
    const instance = mountLiquidCallCta(host.current!, options);
    controller.current = instance;
    // The engine clips its stage to the button box, which turns the outer
    // halo into a hard pastel rectangle. Unclip it so the glow fades out.
    const polish = document.createElement("style");
    polish.textContent =
      ".motion-frame,.motion-body,.stage,.cta-row,.liquid-btn{overflow:visible!important;background:transparent!important}";
    instance.root.appendChild(polish);
    return () => { instance.destroy(); controller.current = null; };
    // Options are updated below without remounting the state machine.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => { controller.current?.update(options ?? {}); }, [options]);
  return <div ref={host} className={className} data-motion-component="liquid-call-cta" />;
}
