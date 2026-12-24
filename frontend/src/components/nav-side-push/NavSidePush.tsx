"use client";
import { useEffect, useRef } from "react";
import { mountNavSidePush, type NavSidePushOptions } from "./NavSidePushEngine.js";
import type { MotionController } from "./motion-runtime";

export function NavSidePush({
  options,
  className,
  initialOpen,
}: {
  options?: NavSidePushOptions;
  className?: string;
  initialOpen?: boolean;
}) {
  const host = useRef<HTMLDivElement>(null);
  const controller = useRef<MotionController | null>(null);
  useEffect(() => {
    const initialOptions =
      initialOpen === undefined ? options : { ...(options ?? {}), open: initialOpen };
    const instance = mountNavSidePush(host.current!, initialOptions);
    controller.current = instance;
    return () => { instance.destroy(); controller.current = null; };
    // Options are updated below without remounting the state machine.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => { controller.current?.update(options ?? {}); }, [options]);
  return <div ref={host} className={className} data-motion-component="nav-side-push" />;
}
