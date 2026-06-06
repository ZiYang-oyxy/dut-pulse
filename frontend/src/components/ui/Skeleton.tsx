interface Props {
  className?: string;
}

export function Skeleton({ className = "" }: Props) {
  return (
    <div
      data-testid="skeleton"
      aria-hidden="true"
      className={`bg-surface-2 rounded animate-[pulse-soft_1.4s_ease-in-out_infinite] ${className}`}
    />
  );
}
