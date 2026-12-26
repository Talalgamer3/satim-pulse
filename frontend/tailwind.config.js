/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: [
          '"Plus Jakarta Sans"',
          '"Inter"',
          "ui-sans-serif",
          "system-ui",
          "-apple-system",
          "BlinkMacSystemFont",
          '"Segoe UI"',
          "sans-serif",
        ],
      },
      colors: {
        canvas: "var(--bg-canvas)",
        surface: "var(--bg-surface)",
        subtle: "var(--bg-subtle)",
        hairline: "var(--border-hairline)",
        brand: {
          DEFAULT: "var(--brand-crimson)",
          hover: "var(--brand-crimson-hover)",
          soft: "var(--brand-crimson-soft)",
          softText: "var(--brand-crimson-soft-text)",
        },
        navy: {
          DEFAULT: "#151D48",
          body: "#5B6178",
          muted: "#737791",
        },
      },
      boxShadow: {
        bento: "0 8px 30px rgba(15, 23, 42, 0.04)",
        bentoDark: "0 12px 32px rgba(0, 0, 0, 0.35)",
        bentoHover: "0 14px 36px rgba(15, 23, 42, 0.08)",
        drawer: "0 25px 50px -12px rgba(11, 13, 18, 0.32)",
      },
      transitionTimingFunction: {
        apple: "cubic-bezier(0.22, 1, 0.36, 1)",
        smooth: "cubic-bezier(0.4, 0, 0.2, 1)",
      },
    },
  },
  plugins: [],
};
