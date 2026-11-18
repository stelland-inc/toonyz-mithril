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
   One grammar everywhere (`motion/presets.ts`): entrances use `EASE_OUT_EXPO`, exits/curtains
   `EASE_IN_OUT` and are shorter; durations `fast` 0.2s (hover/press), `base` 0.35s (small state
   changes), `slow` 0.7s (content reveals), `cinematic` 1.1s (hero/page moments); reveals rise 24px;
   staggers step 0.08s. GSAP is reserved for scroll-scrubbed storytelling.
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
| Type | `font-display` (Playfair Display for Latin; Hangul falls back to Pretendard), `font-ui` (Pretendard), `font-label` (JetBrains Mono; Hangul → Pretendard) | Use `m-italic` for emphasis that may be Korean — it stays upright under `lang="ko"` |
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
| `SegmentedControl` | Joined single-select (Monthly/Yearly, EN/KO, 30s/60s/90s, aspect ratios). |
| `StepIndicator` | Numbered steps with filling connector (creation flow / studio rail). |
| `ProgressBar` | 0–1 or indeterminate; accessible. |
| `Field`, `Input`, `Textarea` | Label + hint/error wired to the control automatically; `leading`/`trailing` adornments; `Textarea autoGrow` grows with its text (`maxRows`). `Select` and `NumberStepper` inside a `Field` are wired the same way (`useFieldProps`). |
| `Select` | Dropdown (Radix) with a glass list; `placeholder` while nothing is chosen. Use instead of a native `<select>`. |
| `NativeSelect` | A real `<select>` (tests drive it with `change`; phones get their picker) that opens the Mithril list with a mouse or trackpad: glass panel, brand tint, check, arrows/Enter/Escape/type-ahead. Takes `<option>` children; `size` `sm`/`md`. Use it for every dropdown in forms. |
| `Checkbox` | The checkbox square (real `<input type="checkbox">`, gradient when checked); put it inside your own `<label>`. |
| `NumberStepper` | Whole numbers: − [ n ] +, typing allowed, kept within `min`..`max` (episode counts, quantities). |
| `Collapse` | Animated show/hide (height + fade, 0.3s `ease-out-expo`); children stay mounted while closed. Every expand/collapse uses it, and plain `<details>` rows animate through `globals.css`. |
| `SectionHeader` | `display` (serif) or `ui` headers with eyebrow and action. |
| `EmptyState`, `ErrorState` | Empty lists; load failures with retry (never show an error as "empty"). |
| `Skeleton`, `Spinner`, `Avatar` | Loading placeholders, inline loading, user initials. |
| `Dialog*` | Radix dialog (focus trap, Escape, outside click). ≥768px: modal that grows out of the control just pressed and shrinks back into it on close (rises in when opened by code). <768px: bottom sheet with a grab handle — drag/flick down to dismiss. `closeLabel` for the ✕ button; `data-dialog-origin` on a wrapper makes the whole card the source. Card → dialog like the App Store: same `layoutId` on a `motion` card and on `DialogContent` (the card expands into the dialog and collapses back), shared icon/title via `useDialogShared()`, everything else in `DialogReveal`; springs `SPRING_EXPAND` / `SPRING_COLLAPSE`. |
| `Reveal`, `Stagger`, `StaggerItem`, `MotionProvider`, presets | Scroll reveals and shared motion values. |

## Effects (`effects/`) — marketing and auth surfaces only, never inside the studio

| Effect | Style | Use |
|---|---|---|
| `Spotlight` | Aceternity | One-time light sweep behind a hero headline (SVG + CSS). |
| `Aurora` | Aceternity | Slow violet light bands behind hero/CTA bands (CSS). |
| `GlowCard` | Aceternity | Card whose glow follows the mouse (CSS variables, no re-render). |
| `Magnet` | React Bits | Primary CTA drifts toward the pointer (fine pointers, motion allowed). |
| `ShinyText`, `GradientText` | React Bits | Sheen on an eyebrow badge; moving gradient on one emphasized word. |

All are written in-repo (no WebGL, no extra packages) and are static under reduced motion.
GSAP is used only for scroll storytelling (`features/landing/components/HowItWorks.tsx`).

## Deliberately not changed (decided in Phase 1)

- `styles/globals.css` still has the block that overrides shadcn's HSL `--background/--foreground`
  (lines ~291-305). It is a pre-existing bug in carried-over screens; new UI does not depend on those
  variables, so it stays until those screens are replaced.
- Body text keeps loading Pretendard from the jsDelivr CDN as before.
