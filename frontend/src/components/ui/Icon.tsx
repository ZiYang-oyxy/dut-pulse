import type { LucideIcon } from "lucide-react";
import type { ComponentPropsWithoutRef } from "react";

interface IconProps extends Omit<ComponentPropsWithoutRef<"svg">, "ref"> {
  as: LucideIcon;
  size?: number;
}

export function Icon({ as: As, size = 14, strokeWidth = 1.75, ...rest }: IconProps) {
  return <As size={size} strokeWidth={strokeWidth} aria-hidden="true" {...rest} />;
}
