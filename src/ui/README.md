# `src/ui` — Mithril design system

Everything the new UI is built from. Carried-over screens (`src/components/**`) do not use it and
render exactly as before; screens move onto it one at a time.

Live reference: **`/design-system`** (dev only, 404 in production builds).

## Rules

1. **Tokens, not hex.** Use the Tailwind names below. Never hard-code `#7C5CFF` or `#619CD1` in new UI.
2. **No copy inside primitives.** Labels, titles and aria-labels are props; callers pass `t('…')` strings.
   `mithril/no-raw-hangul` is enforced for `src/ui/**/*.tsx` (except `preview/`).
3. **Use `cn` from `@/ui`**, not `@/lib/utils`: it knows the custom font sizes, shadows and
   gradients, so `text-display-xl text-ink` keeps both classes.
4. **Motion comes from `motion/react`** (v12) with presets from `@/ui`. `framer-motion` is legacy-only.
   Animate transform/opacity only; `MotionProvider` (root layout) honors reduced motion.
5. **Progress is 0–1**, the same scale job documents use.

## Tokens (`styles/tokens.css` → `tailwind.config.js`)

| Purpose | Tailwind | Value |
|---|---|---|
| Page background | `bg-canvas` | `#0B0912` |
| Cards / panels | `bg-surface`, `bg-surface-raised`, `bg-surface-overlay` | `#13101C` / `#1B1727` / `#231E33` |
| Hairlines | `border-line`, `border-line-strong` | white 8% / 14% |
| Text | `text-ink`, `text-ink-muted`, `text-ink-subtle` | `#F4F2FA` / `#A8A2BB` / `#6E6884` (subtle: large or non-essential text only) |
| Brand | `bg-brand`, `hover:bg-brand-hover`, `text-brand-strong`, `bg-brand-soft`, `bg-brand-gradient` | `#7C5CFF`, `#6A48F0`, `#A893FF`, 14% violet, violet gradient |
| Status | `*-status-{generating,draft,completed,failed,info}` | violet, amber, green, red, blue |
| Effects | `shadow-glow`, `shadow-glow-lg`, `shadow-card`, `shadow-overlay`, `bg-scrim-b`, `bg-scrim-r`, `ease-out-expo` | |
| Type | `font-display` (Playfair Display + Gowun Batang), `font-ui` (Pretendard) | |
| Type scale | `text-display-{2xl,xl,lg,md}`, `text-title-{lg,md}`, `text-body-lg`, `text-body`, `text-small`, `text-micro` | fluid display sizes |

Radius: controls `rounded-xl` or `rounded-full` (pills), cards `rounded-2xl`, dialogs `rounded-3xl`.

## Building blocks (`import { … } from '@/ui'`)

| Component | Use for |
|---|---|
| `Button`, `IconButton` | `primary` (one per view) · `secondary` · `subtle` · `ghost` · `danger` · `link`; `loading`; `asChild` for links. `IconButton` requires `label`. |
| `Badge`, `StatusBadge` | Tags; project/job status with colored dot (`surface="overlay"` on images). |
| `Card` | Surfaces: `default`, `raised`, `interactive`, `glass`. |
| `MediaCard` | Thumbnail cards (showcase, continue, projects, library): `layout` overlay/below, badge, actions, progress, play glyph, whole card is one link (`href`/`onSelect`). |
| `FilterTabs` | Single-select chips with sliding active pill and counts. |
| `StepIndicator` | Numbered steps with filling connector (creation flow / studio rail). |
| `ProgressBar` | 0–1 or indeterminate; accessible. |
| `Field`, `Input`, `Textarea` | Label + hint/error wired to the control automatically; `leading`/`trailing` adornments. |
| `SectionHeader` | `display` (serif) or `ui` headers with eyebrow and action. |
| `EmptyState`, `ErrorState` | Empty lists; load failures with retry (never show an error as "empty"). |
| `Skeleton`, `Spinner`, `Avatar` | Loading placeholders, inline loading, user initials. |
| `Dialog*` | Radix dialog with Mithril skin; `closeLabel` for the ✕ button. |
| `Reveal`, `Stagger`, `StaggerItem`, `MotionProvider`, presets | Scroll reveals and shared motion values. |

## Deliberately not changed (decided in Phase 1)

- `styles/globals.css` still has the block that overrides shadcn's HSL `--background/--foreground`
  (lines ~291-305). It is a pre-existing bug in carried-over screens; new UI does not depend on those
  variables, so it stays until those screens are replaced.
- Body text keeps loading Pretendard from the jsDelivr CDN as before.
