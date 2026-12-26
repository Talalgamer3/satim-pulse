import { useEffect, useLayoutEffect, useRef, useState } from "react";

export interface LiquidTabOption<T extends string> {
  value: T;
  label: string;
  title?: string;
}

interface LiquidGlassTabsProps<T extends string> {
  options: Array<LiquidTabOption<T>>;
  value: T;
  onChange: (next: T) => void;
  ariaLabel?: string;
  size?: "sm" | "md";
  pillShape?: "rounded" | "full";
  className?: string;
}

const useIsomorphicLayoutEffect = typeof window !== "undefined" ? useLayoutEffect : useEffect;

export function LiquidGlassTabs<T extends string>({
  options,
  value,
  onChange,
  ariaLabel,
  size = "sm",
  pillShape = "rounded",
  className = "",
}: LiquidGlassTabsProps<T>) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const itemRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const [pill, setPill] = useState<{ left: number; width: number; measured: boolean }>({
    left: 0,
    width: 0,
    measured: false,
  });

  useIsomorphicLayoutEffect(() => {
    const updatePill = () => {
      const activeEl = itemRefs.current[value];
      if (!activeEl) {
        setPill((prev) => ({ ...prev, measured: false }));
        return;
      }
      const width = activeEl.offsetWidth;
      const left = activeEl.offsetLeft;
      if (width > 0) {
        setPill({ left, width, measured: true });
      } else {
        setPill((prev) => ({ ...prev, measured: false }));
      }
    };

    updatePill();
    let observer: ResizeObserver | undefined;
    if (typeof ResizeObserver !== "undefined" && containerRef.current) {
      observer = new ResizeObserver(updatePill);
      observer.observe(containerRef.current);
    }
    window.addEventListener("resize", updatePill);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", updatePill);
    };
  }, [value, options]);

  const paddingClass =
    pillShape === "full"
      ? "px-3 py-1.5 text-xs"
      : size === "md"
        ? "px-4 py-2 text-xs"
        : "px-3.5 py-1.5 text-xs";
  const containerRadius = pillShape === "full" ? "rounded-full" : "rounded-2xl";
  const itemRadius = pillShape === "full" ? "rounded-full" : "rounded-xl";

  return (
    <div
      ref={containerRef}
      role="group"
      aria-label={ariaLabel}
      className={`relative inline-flex max-w-full flex-nowrap items-center gap-1 overflow-x-auto ${containerRadius} border border-[var(--border-hairline)] bg-[var(--bg-subtle)] p-1 shrink-0 backdrop-blur-md ${className}`}
    >
      {pill.measured ? (
        <span
          aria-hidden="true"
          className={`liquid-glass-pill pointer-events-none absolute top-1 bottom-1 ${itemRadius} transition-[transform,width] duration-[320ms] ease-[cubic-bezier(0.22,1,0.36,1)]`}
          style={{
            width: `${pill.width}px`,
            transform: `translate3d(${pill.left}px, 0, 0)`,
          }}
        />
      ) : null}

      {options.map((opt) => {
        const active = opt.value === value;
        return (
          <button
            key={opt.label}
            ref={(el) => {
              itemRefs.current[opt.value] = el;
            }}
            type="button"
            title={opt.title}
            aria-pressed={active}
            onClick={() => onChange(opt.value)}
            className={`gd-glass-btn relative z-10 whitespace-nowrap ${itemRadius} font-semibold transition-colors duration-200 active:scale-[0.97] tabular-nums focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#D11A2A]/40 ${paddingClass} ${
              active
                ? pill.measured
                  ? "text-white"
                  : "liquid-glass-pill text-white"
                : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
            }`}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}
