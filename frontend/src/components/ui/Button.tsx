import type { LucideIcon } from "lucide-react";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import { Loader2 } from "lucide-react";
import { Icon } from "./Icon";

type Variant = "primary" | "secondary";
type Size = "sm" | "md" | "icon";

interface ButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "type"> {
  variant?: Variant;
  size?: Size;
  loading?: boolean;
  icon?: LucideIcon;
  type?: "button" | "submit" | "reset";
  children?: ReactNode;
}

const VARIANT: Record<Variant, string> = {
  primary:
    "bg-surface-3 border border-border-strong text-fg " +
    "shadow-[inset_0_1px_0_rgba(255,255,255,.06)] " +
    "hover:bg-[#2c3a66] hover:border-[#4a5688] active:translate-y-[1px] " +
    "disabled:opacity-50 disabled:cursor-not-allowed disabled:shadow-none",
  secondary:
    "bg-transparent border border-border text-fg-muted " +
    "hover:bg-surface-2 hover:text-fg hover:border-border-strong active:bg-surface " +
    "disabled:opacity-50 disabled:cursor-not-allowed",
};

const SIZE: Record<Size, string> = {
  sm: "h-7 px-2.5 text-xs gap-1.5 min-w-[64px]",
  md: "h-8 px-4 py-1.5 text-sm gap-2 min-w-[88px]",
  icon: "h-8 w-8 p-0 inline-flex items-center justify-center",
};

export function Button({
  variant = "primary",
  size = "md",
  loading = false,
  icon,
  disabled,
  type = "button",
  className = "",
  children,
  ...rest
}: ButtonProps) {
  const isDisabled = disabled || loading;
  const IconCmp = loading ? Loader2 : icon;
  return (
    <button
      type={type}
      disabled={isDisabled}
      data-loading={loading ? "true" : "false"}
      className={`inline-flex items-center justify-center rounded-md font-semibold leading-none
                  transition-[background-color,box-shadow,filter,transform,border-color] duration-150
                  focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent
                  ${VARIANT[variant]} ${SIZE[size]} ${className}`}
      {...rest}
    >
      {IconCmp && (
        <Icon
          as={IconCmp}
          size={size === "icon" ? 16 : 14}
          className={loading ? "animate-[spin_1s_linear_infinite]" : ""}
          data-testid="btn-icon"
        />
      )}
      {size !== "icon" && children}
    </button>
  );
}
