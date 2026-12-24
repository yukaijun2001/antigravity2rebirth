import type { ComponentProps, ReactNode } from "react";
import { ChevronDown } from "lucide-react";
import { motion, useReducedMotion } from "motion/react";
import { spring } from "../../lib/springs";
import { cn } from "../../lib/utils";
import Switch from "../smoothui/switch";

interface FieldProps {
  children: ReactNode;
  className?: string;
  hint?: ReactNode;
  htmlFor?: string;
  label: ReactNode;
  required?: boolean;
}

/** Label + hint wrapper shared by every import control. */
export function Field({
  children,
  className,
  hint,
  htmlFor,
  label,
  required,
}: FieldProps) {
  return (
    <div className={cn("min-w-0 space-y-1.5", className)}>
      <div className="flex min-h-5 items-center justify-between gap-2">
        <label
          className="flex items-center gap-1 text-[12px] font-medium tracking-[0.01em] text-foreground/82"
          htmlFor={htmlFor}
        >
          {label}
          {required ? <span className="text-brand-ink">*</span> : null}
        </label>
        {hint ? (
          <span className="truncate text-[10.5px] text-muted-foreground/75">
            {hint}
          </span>
        ) : null}
      </div>
      {children}
    </div>
  );
}

type TextInputProps = ComponentProps<"input"> & {
  icon?: ReactNode;
};

export function TextInput({ className, icon, ...props }: TextInputProps) {
  return (
    <div className="group/input relative">
      {icon ? (
        <span className="pointer-events-none absolute top-1/2 left-3 z-10 -translate-y-1/2 text-muted-foreground/65 transition-colors duration-200 group-focus-within/input:text-brand-ink">
          {icon}
        </span>
      ) : null}
      <input
        className={cn(
          "import-control import-input",
          icon && "import-control-icon",
          className
        )}
        {...props}
      />
    </div>
  );
}

type SelectInputProps = ComponentProps<"select"> & {
  icon?: ReactNode;
};

export function SelectInput({
  children,
  className,
  icon,
  ...props
}: SelectInputProps) {
  return (
    <div className="group/input relative">
      {icon ? (
        <span className="pointer-events-none absolute top-1/2 left-3 z-10 -translate-y-1/2 text-muted-foreground/65 transition-colors duration-200 group-focus-within/input:text-brand-ink">
          {icon}
        </span>
      ) : null}
      <select
        className={cn(
          "import-control import-input import-select",
          icon && "import-control-icon",
          className
        )}
        {...props}
      >
        {children}
      </select>
      <ChevronDown
        aria-hidden="true"
        className="pointer-events-none absolute top-1/2 right-3 size-3.5 -translate-y-1/2 text-muted-foreground/60 transition-transform duration-200 group-focus-within/input:rotate-180 group-focus-within/input:text-brand-ink"
      />
    </div>
  );
}

interface ToggleCardProps {
  checked: boolean;
  description: ReactNode;
  icon: ReactNode;
  id: string;
  onCheckedChange: (checked: boolean) => void;
  title: string;
}

/** Settings switch turned into a compact, animated option card. */
export function ToggleCard({
  checked,
  description,
  icon,
  id,
  onCheckedChange,
  title,
}: ToggleCardProps) {
  const shouldReduceMotion = useReducedMotion();

  return (
    <div
      className={cn(
        "group/toggle relative flex min-w-0 items-center gap-3 overflow-hidden rounded-2xl px-3.5 py-3 transition-[background-color,box-shadow,transform] duration-300",
        checked
          ? "bg-brand/[0.085] shadow-[inset_0_0_0_1px_color-mix(in_oklab,var(--color-brand)_26%,transparent),0_12px_28px_-22px_var(--color-brand)]"
          : "bg-foreground/[0.035] shadow-[inset_0_0_0_1px_color-mix(in_oklab,var(--color-foreground)_6%,transparent)] hover:bg-foreground/[0.055]"
      )}
    >
      <span
        aria-hidden="true"
        className={cn(
          "pointer-events-none absolute -top-10 -right-8 size-24 rounded-full bg-brand/25 blur-2xl transition-opacity duration-500",
          checked ? "opacity-100" : "opacity-0"
        )}
      />
      <label
        className="relative flex min-w-0 flex-1 cursor-pointer items-center gap-3"
        htmlFor={id}
      >
        <motion.span
          animate={
            shouldReduceMotion
              ? undefined
              : checked
                ? { rotate: [0, -8, 0], scale: [1, 1.12, 1] }
                : { rotate: 0, scale: 1 }
          }
          className={cn(
            "grid size-9 shrink-0 place-items-center rounded-xl transition-[background-color,color,box-shadow] duration-300 [&_svg]:size-4",
            checked
              ? "bg-gradient-to-br from-brand to-brand-secondary text-on-brand shadow-[0_6px_16px_-8px_var(--color-brand)]"
              : "bg-foreground/[0.06] text-muted-foreground"
          )}
          transition={shouldReduceMotion ? { duration: 0 } : spring.moderate}
        >
          {icon}
        </motion.span>
        <span className="min-w-0">
          <span className="flex items-center gap-2 text-[12.5px] font-medium text-foreground">
            {title}
            <span
              className={cn(
                "rounded-full px-1.5 py-px text-[9.5px] leading-4 font-medium tracking-wide transition-colors duration-200",
                checked
                  ? "bg-brand/15 text-brand-ink"
                  : "bg-foreground/[0.055] text-muted-foreground"
              )}
            >
              {checked ? "已开启" : "关闭"}
            </span>
          </span>
          <span className="mt-0.5 block text-[10.5px] leading-snug text-muted-foreground/80">
            {description}
          </span>
        </span>
      </label>
      <Switch
        aria-label={title}
        checked={checked}
        className="relative shrink-0"
        id={id}
        onCheckedChange={onCheckedChange}
      />
    </div>
  );
}
