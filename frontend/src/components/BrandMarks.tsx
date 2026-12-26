import { useState } from "react";

interface BrandMarkProps {
  className?: string;
}

/**
 * Official SATIM Pulse transparent emblem adapting the red circular triple-stripe "S"
 * with frosted white-glass specular sheen and a subtle pulse accent.
 * Renders background-free RGBA PNG over Light & Dark glass, with inline SVG fallback.
 */
export function SatimPulseMark({ className = "h-10 w-10" }: BrandMarkProps) {
  const [imgFailed, setImgFailed] = useState(false);

  if (!imgFailed) {
    return (
      <img
        src="/assets/satim-pulse-logo.png"
        alt="SATIM Pulse logo"
        onError={() => setImgFailed(true)}
        className={`${className} shrink-0 bg-transparent object-contain drop-shadow-[0_4px_10px_rgba(209,26,42,0.25)]`}
      />
    );
  }

  return (
    <svg
      viewBox="0 0 64 64"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-label="SATIM Pulse logo"
      className={`${className} shrink-0 bg-transparent object-contain drop-shadow-[0_4px_10px_rgba(209,26,42,0.25)]`}
    >
      <defs>
        <linearGradient id="satimPulseCircleBg" x1="6" y1="6" x2="58" y2="58" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#E62637" />
          <stop offset="100%" stopColor="#A51220" />
        </linearGradient>
      </defs>
      <circle cx="32" cy="32" r="29" fill="url(#satimPulseCircleBg)" />
      <circle cx="32" cy="32" r="27.5" stroke="#FFFFFF" strokeOpacity="0.45" strokeWidth="1.5" />
      <path
        d="M41 18.5C36.8 15.6 29.6 15.7 25.5 19.3C22.2 22.3 22.5 27.1 26.5 29.2L36.5 34.4C40.1 36.3 40.3 41 37 43.7C33.1 46.8 26.2 46.5 22.2 43.6"
        stroke="#FFFFFF"
        strokeWidth="3.6"
        strokeLinecap="round"
      />
      <path
        d="M38 22.8C35 21.1 30.5 21.2 28.3 23.3C26.7 24.9 27 27 29.2 28.2L35.4 31.4C38.6 33.1 39 37.5 36 39.6C33.1 41.7 28.2 41.5 25.1 39.5"
        stroke="#FFFFFF"
        strokeOpacity="0.92"
        strokeWidth="2.4"
        strokeLinecap="round"
      />
      <path
        d="M15 50H24L27.2 45.8L31.2 53L34.8 47.4L37.8 50H49"
        stroke="#FFFFFF"
        strokeWidth="2.1"
        strokeLinecap="round"
        strokeLinejoin="round"
        opacity="0.92"
      />
    </svg>
  );
}

/**
 * Transparent liquid-glass Ask SATIM AI orb emblem fusing SATIM's circular "S"
 * with a neural spark in Crimson, Midnight Navy, and Pearl White.
 */
export function AskSatimMark({ className = "h-10 w-10" }: BrandMarkProps) {
  const [imgFailed, setImgFailed] = useState(false);

  if (!imgFailed) {
    return (
      <img
        src="/assets/ask-satim-ai-logo.png"
        alt="Ask SATIM AI logo"
        onError={() => setImgFailed(true)}
        className={`${className} shrink-0 bg-transparent object-contain drop-shadow-[0_4px_12px_rgba(209,26,42,0.28)]`}
      />
    );
  }

  return (
    <svg
      viewBox="0 0 64 64"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-label="Ask SATIM AI logo"
      className={`${className} shrink-0 bg-transparent object-contain drop-shadow-[0_4px_12px_rgba(209,26,42,0.28)]`}
    >
      <defs>
        <linearGradient id="askSatimOrbBg" x1="8" y1="6" x2="56" y2="58" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#E12535" />
          <stop offset="56%" stopColor="#7C1838" />
          <stop offset="100%" stopColor="#151D48" />
        </linearGradient>
      </defs>
      <circle cx="32" cy="32" r="29" fill="url(#askSatimOrbBg)" />
      <circle cx="32" cy="32" r="27.5" stroke="#FFFFFF" strokeOpacity="0.42" strokeWidth="1.5" />
      <path
        d="M31 16C22.2 16 15 22.3 15 30.1C15 34 16.8 37.5 19.7 40.1L17.8 47.2L25.2 43.7C27 44.2 29 44.4 31 44.4C39.8 44.4 47 38.1 47 30.1C47 22.3 39.8 16 31 16Z"
        fill="#FFFFFF"
        fillOpacity="0.16"
        stroke="#FFFFFF"
        strokeOpacity="0.72"
        strokeWidth="1.6"
      />
      <path
        d="M36.5 23.2C33.6 21.4 29 21.5 26.6 23.9C24.6 25.9 24.8 28.9 27.5 30.2L33.8 33.4C36.1 34.6 36.3 37.6 34.1 39.2C31.6 41 27.2 40.8 24.7 39"
        stroke="#FFFFFF"
        strokeWidth="3"
        strokeLinecap="round"
      />
      <path
        d="M47 13L48.4 16.8L52.2 18.2L48.4 19.6L47 23.4L45.6 19.6L41.8 18.2L45.6 16.8L47 13Z"
        fill="#FFFFFF"
      />
    </svg>
  );
}
