import scrollbarHide from 'tailwind-scrollbar-hide';
const flowbite = require("flowbite-react/tailwind");

/** @type {import('tailwindcss').Config} */
module.exports = {
  darkMode: "class",
  content: [
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
    "./pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
    // Or if using `src` directory:
    "./src/**/*.{js,ts,jsx,tsx,mdx}",
    "./node_modules/flowbite/**/*.js",
    flowbite.content(),
  ],
  theme: {
    extend: {
      fontFamily: {
        pretendard: ["var(--font-pretendard)"],
        "pretendard-jp": ["var(--font-pretendard-jp)"],
        "pretendard-std": ["var(--font-pretendard-std)"], // Latin optimized
        sans: ["Arial", "sans-serif"],
        "gowun-batang": ["Gowun Batang", "serif"],
        "nanum-gothic": ["Nanum Gothic", "sans-serif"],
        oxanium: ["Oxanium", "sans-serif"],
        // Mithril design system: serif for headlines, Pretendard for UI text.
        // Latin glyphs come from the first font; Hangul falls through to Pretendard.
        display: ["var(--font-display)", "Pretendard", "\"Pretendard JP\"", "\"Apple SD Gothic Neo\"", "\"Noto Sans KR\"", "Georgia", "serif"],
        ui: ["Pretendard", "\"Pretendard JP\"", "-apple-system", "system-ui", "\"Apple SD Gothic Neo\"", "\"Noto Sans KR\"", "sans-serif"],
        label: ["var(--font-label)", "Pretendard", "\"Apple SD Gothic Neo\"", "ui-monospace", "SFMono-Regular", "Menlo", "monospace"],
      },
      // Mithril type scale (new UI). Display sizes are fluid.
      fontSize: {
        "display-2xl": ["clamp(2.75rem, 6.2vw, 5.5rem)", { lineHeight: "1.02", letterSpacing: "-0.02em" }],
        "display-xl": ["clamp(2.25rem, 4.6vw, 4rem)", { lineHeight: "1.05", letterSpacing: "-0.015em" }],
        "display-lg": ["clamp(1.875rem, 3.4vw, 2.75rem)", { lineHeight: "1.1", letterSpacing: "-0.01em" }],
        "display-md": ["clamp(1.5rem, 2.4vw, 2rem)", { lineHeight: "1.15", letterSpacing: "-0.01em" }],
        "title-lg": ["1.375rem", { lineHeight: "1.3", letterSpacing: "-0.01em" }],
        "title-md": ["1.125rem", { lineHeight: "1.4" }],
        "body-lg": ["1.0625rem", { lineHeight: "1.65" }],
        body: ["0.9375rem", { lineHeight: "1.6" }],
        small: ["0.8125rem", { lineHeight: "1.5" }],
        micro: ["0.6875rem", { lineHeight: "1.4", letterSpacing: "0.14em" }],
      },
      boxShadow: {
        glow: "0 0 0 1px rgb(var(--m-brand-strong) / 0.35), 0 10px 32px -8px rgb(var(--m-brand) / 0.55)",
        "glow-lg": "0 0 0 1px rgb(var(--m-brand-strong) / 0.45), 0 18px 56px -12px rgb(var(--m-brand) / 0.65)",
        card: "inset 0 1px 0 rgb(var(--m-line) / 0.04), 0 24px 48px -24px rgb(0 0 0 / 0.7)",
        overlay: "inset 0 1px 0 rgb(var(--m-line) / 0.06), 0 24px 64px -16px rgb(0 0 0 / 0.8)",
      },
      backgroundImage: {
        "brand-gradient": "linear-gradient(135deg, rgb(139 108 255) 0%, rgb(var(--m-brand-deep)) 100%)",
        "scrim-b": "linear-gradient(to top, rgb(var(--m-canvas) / 0.92) 0%, rgb(var(--m-canvas) / 0.35) 45%, transparent 75%)",
        "scrim-r": "linear-gradient(to right, rgb(var(--m-canvas) / 0.95) 0%, rgb(var(--m-canvas) / 0.55) 45%, transparent 80%)",
        sheen: "linear-gradient(110deg, transparent 30%, rgb(var(--m-line) / 0.06) 50%, transparent 70%)",
      },
      transitionTimingFunction: {
        "out-expo": "cubic-bezier(0.16, 1, 0.3, 1)",
      },
      colors: {
        // Tailwind's default `gray` scale leans blue (e.g. gray-900 = #111827).
        // Swapped for a true neutral scale so dark-mode surfaces read as
        // clean black instead of navy.
        gray: {
          50: '#fafafa',
          100: '#f5f5f5',
          200: '#e5e5e5',
          300: '#d4d4d4',
          400: '#a3a3a3',
          500: '#737373',
          600: '#525252',
          700: '#404040',
          800: '#262626',
          900: '#171717',
          950: '#0a0a0a',
        },
        'base-100': 'hsl(var(--base-100) / <alpha-value>)',
        'base-200': 'hsl(var(--base-200) / <alpha-value>)',
        'base-300': 'hsl(var(--base-300) / <alpha-value>)',
        'base-content': 'hsl(var(--base-content) / <alpha-value>)',
        info: 'hsl(var(--info) / <alpha-value>)',
        success: 'hsl(var(--success) / <alpha-value>)',
        warning: 'hsl(var(--warning) / <alpha-value>)',
        error: 'hsl(var(--error) / <alpha-value>)',
        neutral: 'hsl(var(--neutral) / <alpha-value>)',
        border: "hsl(var(--border))",
        input: "hsl(var(--input))",
        ring: "hsl(var(--ring))",
        background: "hsl(var(--background))",
        foreground: "hsl(var(--foreground))",
        primary: {
          DEFAULT: "hsl(var(--primary))",
          foreground: "hsl(var(--primary-foreground))",
        },
        secondary: {
          DEFAULT: "hsl(var(--secondary))",
          foreground: "hsl(var(--secondary-foreground))",
        },
        destructive: {
          DEFAULT: "hsl(var(--destructive))",
          foreground: "hsl(var(--destructive-foreground))",
        },
        muted: {
          DEFAULT: "hsl(var(--muted))",
          foreground: "hsl(var(--muted-foreground))",
        },
        accent: {
          DEFAULT: "hsl(var(--accent))",
          foreground: "hsl(var(--accent-foreground))",
        },
        popover: {
          DEFAULT: "hsl(var(--popover))",
          foreground: "hsl(var(--popover-foreground))",
        },
        card: {
          DEFAULT: "hsl(var(--card))",
          foreground: "hsl(var(--card-foreground))",
        },
        // ── Mithril design tokens (src/ui/styles/tokens.css) ──────────────
        // New UI only. Legacy screens keep using the shadcn names above.
        canvas: 'rgb(var(--m-canvas) / <alpha-value>)',
        surface: {
          DEFAULT: 'rgb(var(--m-surface) / <alpha-value>)',
          raised: 'rgb(var(--m-surface-raised) / <alpha-value>)',
          overlay: 'rgb(var(--m-surface-overlay) / <alpha-value>)',
        },
        line: {
          DEFAULT: 'rgb(var(--m-line) / 0.08)',
          strong: 'rgb(var(--m-line) / 0.14)',
        },
        ink: {
          DEFAULT: 'rgb(var(--m-ink) / <alpha-value>)',
          muted: 'rgb(var(--m-ink-muted) / <alpha-value>)',
          subtle: 'rgb(var(--m-ink-subtle) / <alpha-value>)',
        },
        brand: {
          DEFAULT: 'rgb(var(--m-brand) / <alpha-value>)',
          hover: 'rgb(var(--m-brand-hover) / <alpha-value>)',
          strong: 'rgb(var(--m-brand-strong) / <alpha-value>)',
          deep: 'rgb(var(--m-brand-deep) / <alpha-value>)',
          soft: 'rgb(var(--m-brand) / 0.14)',
        },
        status: {
          generating: 'rgb(var(--m-status-generating) / <alpha-value>)',
          draft: 'rgb(var(--m-status-draft) / <alpha-value>)',
          completed: 'rgb(var(--m-status-completed) / <alpha-value>)',
          failed: 'rgb(var(--m-status-failed) / <alpha-value>)',
          info: 'rgb(var(--m-status-info) / <alpha-value>)',
          pending: 'rgb(var(--m-status-pending) / <alpha-value>)',
        },
        sidebar: {
          DEFAULT: 'hsl(var(--sidebar-background))',
          foreground: 'hsl(var(--sidebar-foreground))',
          primary: 'hsl(var(--sidebar-primary))',
          'primary-foreground': 'hsl(var(--sidebar-primary-foreground))',
          accent: 'hsl(var(--sidebar-accent))',
          'accent-foreground': 'hsl(var(--sidebar-accent-foreground))',
          border: 'hsl(var(--sidebar-border))',
          ring: 'hsl(var(--sidebar-ring))',
        },
      },
      keyframes: {
        "accordion-down": {
          from: { height: 0 },
          to: { height: "var(--radix-accordion-content-height)" },
        },
        "accordion-up": {
          from: { height: "var(--radix-accordion-content-height)" },
          to: { height: 0 },
        },
        spin: {
          '0%': { transform: 'rotate(0deg)' },
          '100%': { transform: 'rotate(360deg)' },
        },
        'fade-in': {
          from: { opacity: '0', transform: 'translateY(6px)' },
          to: { opacity: '1', transform: 'translateY(0)' },
        },
        // Magic UI rainbow-button (https://magicui.design/docs/components/rainbow-button)
        rainbow: {
          '0%': { 'background-position': '0%' },
          '100%': { 'background-position': '200%' },
        },
        // Mithril: skeleton sheen and indeterminate progress
        'm-sheen': {
          from: { 'background-position': '200% 0' },
          to: { 'background-position': '-200% 0' },
        },
        'm-indeterminate': {
          '0%': { transform: 'translateX(-100%)' },
          '100%': { transform: 'translateX(250%)' },
        },
        // Mithril effects (src/ui/effects)
        'm-aurora': {
          '0%': { 'background-position': '50% 50%, 50% 50%' },
          '100%': { 'background-position': '350% 50%, 350% 50%' },
        },
        'm-shine': {
          '0%': { 'background-position': '100% 0' },
          '100%': { 'background-position': '-100% 0' },
        },
        'm-spotlight': {
          '0%': { opacity: '0', transform: 'translate(-72%, -62%) scale(0.5)' },
          '100%': { opacity: '1', transform: 'translate(-50%, -40%) scale(1)' },
        },
        'm-marquee-y': {
          from: { transform: 'translateY(0)' },
          to: { transform: 'translateY(-50%)' },
        },
        'm-gradient-x': {
          '0%, 100%': { 'background-position': '0% 50%' },
          '50%': { 'background-position': '100% 50%' },
        },
        'm-marquee-x': {
          from: { transform: 'translateX(0)' },
          to: { transform: 'translateX(-50%)' },
        },
        'm-letterbox-fallback': {
          to: { transform: 'scaleY(0)' },
        },
        // Studio console: reading head over the manuscript, blinking REC light.
        'm-scan': {
          '0%': { transform: 'translateY(-10%)', opacity: '0' },
          '10%, 85%': { opacity: '1' },
          '100%': { transform: 'translateY(900%)', opacity: '0' },
        },
        'm-blink': {
          '0%, 100%': { opacity: '1' },
          '50%': { opacity: '0.25' },
        },
        // Autoplay progress (gallery filmstrip).
        'm-progress': {
          from: { transform: 'scaleX(0)' },
          to: { transform: 'scaleX(1)' },
        },
      },
      animation: {
        "accordion-down": "accordion-down 0.2s ease-out",
        "accordion-up": "accordion-up 0.2s ease-out",
        'spin': 'spin 1s linear infinite',
        'fade-in': 'fade-in 0.2s ease-out',
        rainbow: 'rainbow var(--speed, 2s) infinite linear',
        'm-sheen': 'm-sheen 1.8s linear infinite',
        'm-indeterminate': 'm-indeterminate 1.4s cubic-bezier(0.65, 0, 0.35, 1) infinite',
        'm-aurora': 'm-aurora 60s linear infinite',
        'm-shine': 'm-shine 4s linear infinite',
        'm-spotlight': 'm-spotlight 2s cubic-bezier(0.16, 1, 0.3, 1) 0.75s 1 forwards',
        'm-marquee-y': 'm-marquee-y var(--m-marquee-duration, 40s) linear infinite',
        'm-gradient-x': 'm-gradient-x 8s ease-in-out infinite',
        'm-marquee-x': 'm-marquee-x var(--m-marquee-duration, 60s) linear infinite',
        'm-letterbox-fallback': 'm-letterbox-fallback 0.6s ease 1.8s forwards',
        'm-progress': 'm-progress 5s linear forwards',
        'm-scan': 'm-scan 2.2s cubic-bezier(0.45, 0, 0.55, 1) infinite',
        'm-blink': 'm-blink 1.6s steps(2, jump-none) infinite',
      },
    },
  },
  plugins: [
    scrollbarHide,
    flowbite.plugin(),
    require("tailwindcss-animate"),
    require('@tailwindcss/typography'),
    function ({ addUtilities }) {
      const newUtilities = {
        ".nanum-gothic": {
          fontFamily: '"Nanum Gothic", sans-serif',
          fontWeight: "400",
          fontStyle: "normal",
        },
        ".nanum-gothic-bold": {
          fontFamily: '"Nanum Gothic", sans-serif',
          fontWeight: "700",
          fontStyle: "normal",
        },
        ".nanum-gothic-extrabold": {
          fontFamily: '"Nanum Gothic", sans-serif',
          fontWeight: "800",
          fontStyle: "normal",
        },
      };
      addUtilities(newUtilities);
    },
  ],
};
