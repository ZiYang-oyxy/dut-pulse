import { useRef } from "react";

interface Option<T extends string> {
  value: T;
  label: string;
}

interface Props<T extends string> {
  value: T;
  options: ReadonlyArray<Option<T>>;
  onChange: (next: T) => void;
  ariaLabel?: string;
  "data-testid"?: string;
  optionTestId?: (v: T) => string;
}

export function SegmentedControl<T extends string>({
  value,
  options,
  onChange,
  ariaLabel,
  "data-testid": testId,
  optionTestId,
}: Props<T>) {
  const refs = useRef<Array<HTMLButtonElement | null>>([]);
  const idx = options.findIndex((o) => o.value === value);

  function onKey(e: React.KeyboardEvent<HTMLButtonElement>) {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    const dir = e.key === "ArrowRight" ? 1 : -1;
    const next = (idx + dir + options.length) % options.length;
    onChange(options[next].value);
    refs.current[next]?.focus();
  }

  return (
    <div
      role="radiogroup"
      aria-label={ariaLabel}
      data-testid={testId}
      className="bg-surface border border-border rounded-md p-[3px] inline-flex"
    >
      {options.map((opt, i) => {
        const selected = opt.value === value;
        return (
          <button
            key={opt.value}
            ref={(el) => (refs.current[i] = el)}
            type="button"
            role="radio"
            aria-checked={selected}
            tabIndex={selected ? 0 : -1}
            data-testid={optionTestId ? optionTestId(opt.value) : undefined}
            data-selected={selected ? "true" : "false"}
            onClick={() => onChange(opt.value)}
            onKeyDown={onKey}
            className={`px-3.5 py-1 rounded-[6px] text-xs leading-none transition-colors
                        focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent
                        ${
                          selected
                            ? "bg-gradient-to-b from-[#1a2036] to-[#161c30] text-fg font-semibold shadow-[inset_0_1px_0_rgba(255,255,255,.06)]"
                            : "text-fg-muted hover:text-fg"
                        }`}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}
