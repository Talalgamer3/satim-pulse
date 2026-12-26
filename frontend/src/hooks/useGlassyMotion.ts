import type { RefObject } from "react";
import { useGSAP } from "@gsap/react";
import gsap from "gsap";

gsap.registerPlugin(useGSAP);

export function shouldSkipMotion(): boolean {
  if (typeof window === "undefined") return true;
  if (typeof navigator !== "undefined" && /jsdom/i.test(navigator.userAgent)) {
    return true;
  }
  if (
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  ) {
    return true;
  }
  return false;
}

function formatAnimatedNumber(
  val: number,
  decimals: number,
  prefix: string,
  suffix: string,
  compactMode?: string
): string {
  if (compactMode === "dzd") {
    if (Math.abs(val) >= 1_000_000) {
      return `${prefix}${(val / 1_000_000).toFixed(1)}M DZD${suffix}`;
    }
    if (Math.abs(val) >= 1_000) {
      return `${prefix}${(val / 1_000).toFixed(0)}K DZD${suffix}`;
    }
    return `${prefix}${Math.round(val).toLocaleString("en-US")} DZD${suffix}`;
  }
  const formatted =
    decimals > 0
      ? val.toLocaleString("en-US", {
          minimumFractionDigits: decimals,
          maximumFractionDigits: decimals,
        })
      : Math.round(val).toLocaleString("en-US");
  return `${prefix}${formatted}${suffix}`;
}

function animateCountersIn(root: HTMLElement, fromPrevious: boolean): void {
  const counters = root.querySelectorAll<HTMLElement>("[data-gd-count]");
  counters.forEach((el, idx) => {
    const rawTarget = Number(el.dataset.gdCount);
    if (!Number.isFinite(rawTarget)) return;

    const decimals = Number(el.dataset.gdDecimals ?? "0");
    const prefix = el.dataset.gdPrefix ?? "";
    const suffix = el.dataset.gdSuffix ?? "";
    const compactMode = el.dataset.gdCompact;
    const finalText = el.dataset.gdFinal ?? el.textContent ?? "";
    el.dataset.gdFinal = finalText;

    const prevVal = fromPrevious && el.dataset.gdPrev !== undefined ? Number(el.dataset.gdPrev) : 0;
    const startVal = Number.isFinite(prevVal) ? prevVal : 0;

    if (fromPrevious && Math.abs(startVal - rawTarget) < 1e-9) {
      return;
    }

    const proxy = { val: startVal };
    const delay = fromPrevious ? 0 : Math.min(idx * 0.02, 0.24);

    if (!fromPrevious) {
      gsap.fromTo(
        el,
        { opacity: 0.25, filter: "blur(6px)", y: 4 },
        {
          opacity: 1,
          filter: "blur(0px)",
          y: 0,
          duration: 0.55,
          delay,
          ease: "power3.out",
          clearProps: "filter,opacity,transform",
        }
      );
    }

    gsap.to(proxy, {
      val: rawTarget,
      duration: fromPrevious ? 0.52 : 0.85,
      delay,
      ease: "power2.out",
      onUpdate: () => {
        el.textContent = formatAnimatedNumber(proxy.val, decimals, prefix, suffix, compactMode);
      },
      onComplete: () => {
        el.dataset.gdPrev = String(rawTarget);
        if (finalText) {
          el.textContent = finalText;
        }
      },
    });
  });
}

/**
 * Full spatial White-Glass / Obsidian-Glass entrance choreography:
 * - `[data-gd-enter]`: staggered glass card entrance with soft blur-to-sharp reveal
 * - `[data-gd-text]` & card headings (`h2`, `h3`): background-matched blurry text fade-in
 * - `[data-gd-chart]`: smooth blurry scale-and-fade graph visualization entrance
 * - `[data-gd-bar]`: horizontal capacity/progress bar sweep (scaleX 0 -> 1)
 * - `[data-gd-row]`: gentle staggered table row fade-in
 * - `[data-gd-count]`: animated blur-to-sharp numeric counters for every KPI & statistic
 *
 * Safely no-ops under prefers-reduced-motion and jsdom so Vitest assertions
 * always observe exact final values synchronously.
 */
export function useGlassyViewMotion(
  scopeRef: RefObject<HTMLElement | null>,
  deps: ReadonlyArray<unknown> = []
): void {
  useGSAP(
    () => {
      const root = scopeRef.current;
      if (!root || shouldSkipMotion()) return;

      const cards = root.querySelectorAll<HTMLElement>("[data-gd-enter]");
      if (cards.length > 0) {
        gsap.from(cards, {
          y: 18,
          opacity: 0,
          filter: "blur(7px)",
          stagger: 0.045,
          duration: 0.58,
          ease: "power3.out",
          clearProps: "transform,opacity,filter",
        });
      }

      const texts = root.querySelectorAll<HTMLElement>(
        "[data-gd-text], .satim-card h2, .satim-card h3"
      );
      if (texts.length > 0) {
        gsap.from(texts, {
          y: 9,
          opacity: 0,
          filter: "blur(8px)",
          stagger: 0.03,
          duration: 0.54,
          delay: 0.05,
          ease: "power3.out",
          clearProps: "transform,opacity,filter",
        });
      }

      const charts = root.querySelectorAll<HTMLElement>("[data-gd-chart]");
      if (charts.length > 0) {
        gsap.from(charts, {
          opacity: 0,
          y: 16,
          scale: 0.975,
          filter: "blur(12px)",
          duration: 0.72,
          delay: 0.09,
          stagger: 0.065,
          ease: "power3.out",
          clearProps: "transform,opacity,filter",
        });
      }

      const bars = root.querySelectorAll<HTMLElement>("[data-gd-bar]");
      if (bars.length > 0) {
        gsap.from(bars, {
          scaleX: 0,
          opacity: 0.4,
          transformOrigin: "left center",
          duration: 0.68,
          stagger: 0.035,
          delay: 0.16,
          ease: "power3.out",
          clearProps: "transform,opacity",
        });
      }

      const rows = root.querySelectorAll<HTMLElement>("[data-gd-row]");
      if (rows.length > 0) {
        gsap.from(rows, {
          y: 8,
          opacity: 0,
          filter: "blur(4px)",
          stagger: { each: 0.025, from: "start" },
          duration: 0.42,
          delay: 0.08,
          ease: "power2.out",
          clearProps: "transform,opacity,filter",
        });
      }

      animateCountersIn(root, false);
    },
    { scope: scopeRef, dependencies: [...deps], revertOnUpdate: true }
  );
}

/**
 * Smoothly transitions `[data-gd-count]` numerals from their previous value to their
 * new value whenever interactive parameters (like the threshold slider) update,
 * without re-animating the enclosing cards.
 */
export function useGlassyCounters(
  scopeRef: RefObject<HTMLElement | null>,
  deps: ReadonlyArray<unknown> = []
): void {
  useGSAP(
    () => {
      const root = scopeRef.current;
      if (!root || shouldSkipMotion()) return;
      // Clear cached gdFinal so updated React textContent is captured cleanly
      root.querySelectorAll<HTMLElement>("[data-gd-count]").forEach((el) => {
        delete el.dataset.gdFinal;
      });
      animateCountersIn(root, true);
    },
    { scope: scopeRef, dependencies: [...deps] }
  );
}
