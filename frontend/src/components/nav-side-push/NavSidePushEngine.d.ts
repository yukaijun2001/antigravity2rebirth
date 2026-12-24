import type { MotionOptions, MotionController } from "./motion-runtime";
export interface NavSidePushOptions extends MotionOptions {
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  onNavigate?: (label: string) => void;
  images?: Record<string, string>;
  labels?: Record<string, string>;
}
export function mountNavSidePush(target: HTMLElement, options?: NavSidePushOptions): Omit<MotionController, "update"> & { update(options: NavSidePushOptions): void };
