import { useRef } from "react";
import { motion, useInView, useReducedMotion } from "motion/react";

const DURATION_S = 0.65;
const STAGGER_MS = 18;
const EASE = [0.22, 1, 0.36, 1] as const;

export interface SoftBlurInProps {
  children: string;
  delay?: number;
  stagger?: number;
  className?: string;
}

/**
 * Apple-style per-character blur-reveal entrance for key dashboard titles.
 * Preserves normal ASCII spaces so DOM text queries match seamlessly,
 * while respecting prefers-reduced-motion and @media print.
 */
export function SoftBlurIn({
  children,
  delay = 0,
  stagger = STAGGER_MS,
  className = "",
}: SoftBlurInProps) {
  const ref = useRef<HTMLSpanElement | null>(null);
  const isInView = useInView(ref, { once: true });
  const prefersReducedMotion = useReducedMotion();

  const shouldReveal = typeof IntersectionObserver === "undefined" ? true : isInView;
  const chars = Array.from(children);

  if (prefersReducedMotion) {
    return (
      <span ref={ref} className={className}>
        {children}
      </span>
    );
  }

  return (
    <span ref={ref} className={`whitespace-nowrap ${className}`.trim()}>
      {chars.map((char, index) => (
        <motion.span
          key={`${index}-${char}`}
          initial={{ opacity: 0, y: 12, filter: "blur(10px)" }}
          animate={
            shouldReveal
              ? { opacity: 1, y: 0, filter: "blur(0px)" }
              : { opacity: 0, y: 12, filter: "blur(10px)" }
          }
          transition={{
            duration: DURATION_S,
            delay: (delay + index * stagger) / 1000,
            ease: EASE,
          }}
          className="soft-blur-char print:opacity-100 print:blur-none print:transform-none"
          style={{ display: "inline-block", whiteSpace: "pre" }}
        >
          {char === " " ? " " : char}
        </motion.span>
      ))}
    </span>
  );
}
