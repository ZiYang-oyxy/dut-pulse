/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: "class",
  theme: {
    extend: {
      colors: {
        bg: "var(--bg)",
        surface: "var(--surface)",
        "surface-2": "var(--surface-2)",
        "surface-3": "var(--surface-3)",
        border: "var(--border)",
        "border-strong": "var(--border-strong)",
        fg: "var(--fg)",
        "fg-muted": "var(--fg-muted)",
        "fg-subtle": "var(--fg-subtle)",
        accent: "var(--accent)",
        "accent-2": "var(--accent-2)",
        "accent-fg": "var(--accent-fg)",

        // 旧 alias(兼容现有测试与组件,值同步至新 spec)
        panel: "var(--surface)",
        muted: "var(--fg-muted)",

        state: {
          busy: "#FF5577",
          occupied: "#FFB347",
          idle: "#58D6FF",
          free: "#00E0A4",
          unreach: "#51616A",
          stale: "#6F8087",
          authfail: "#A78BFA",
        },
      },
      fontFamily: {
        sans: ["Geist", "Inter", "system-ui", "sans-serif"],
        mono: ["JetBrains Mono", "Berkeley Mono", "ui-monospace", "monospace"],
      },
      fontSize: {
        xs: ["11px", { lineHeight: "1.45" }],
        sm: ["12.5px", { lineHeight: "1.45" }],
        base: ["13.5px", { lineHeight: "1.45" }],
        md: ["15px", { lineHeight: "1.45" }],
        lg: ["18px", { lineHeight: "1.4" }],
        xl: ["22px", { lineHeight: "1.3" }],
        "2xl": ["26px", { lineHeight: "1.2" }],
      },
      borderRadius: {
        sm: "6px",
        md: "8px",
        lg: "12px",
      },
      boxShadow: {
        card: "inset 0 1px 0 rgba(255,255,255,.05), 0 1px 0 rgba(0,0,0,.25), 0 8px 24px -12px rgba(0,0,0,.5)",
        accent:
          "0 6px 20px rgba(6,182,212,.45), inset 0 1px 0 rgba(255,255,255,.18)",
        toast: "0 10px 30px rgba(0,0,0,.4), 0 0 0 1px var(--border)",
        panel:
          "0 0 0 1px rgba(0,224,164,.06), 0 1px 0 rgba(0,0,0,.45), 0 12px 32px -16px rgba(0,0,0,.7)",
        glow: "0 0 0 1px rgba(0,224,164,.35), 0 0 24px -6px rgba(0,224,164,.55)",
      },
    },
  },
  plugins: [],
};
