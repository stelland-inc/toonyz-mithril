/**
 * "Fix this" routing (handoff §4.4, P0-4). A blocker names a stable target, not text to search
 * for: `{ stage, id }`, where `id` matches a `data-fix-id` attribute on the step that owns it.
 *
 * `requestFix` asks the shell to open the stage; the shell then calls `revealWhenReady`, which
 * announces the id (so a step with tabs can open the right tab: listen with `onFixRequest`),
 * waits for the element to render, opens any closed `<details>` around it, scrolls it to the
 * middle of the screen, focuses it and highlights it for a moment.
 */

export interface FixTarget {
  /** RC3 stage id: 1, 40, 41, 42, 43, 44, 45. */
  stage: number;
  /** The `data-fix-id` of the element to show, e.g. `sheet:C_HERO`. Leave out to open the step only. */
  id?: string;
}

const FIX_EVENT = 'mithril:fix-request';
const REVEAL_EVENT = 'mithril:fix-reveal';
const HIGHLIGHT_MS = 2400;
const WAIT_MS = 4000;

export function requestFix(target: FixTarget): void {
  if (typeof window === 'undefined') return;
  window.dispatchEvent(new CustomEvent<FixTarget>(FIX_EVENT, { detail: target }));
}

/** The shell listens here and opens the stage. Returns the unsubscribe function. */
export function onFixRequest(cb: (target: FixTarget) => void): () => void {
  const handler = (e: Event) => cb((e as CustomEvent<FixTarget>).detail);
  window.addEventListener(FIX_EVENT, handler);
  return () => window.removeEventListener(FIX_EVENT, handler);
}

/** A step with its own tabs listens here and opens the tab that holds `id`. */
export function onFixReveal(cb: (id: string) => void): () => void {
  const handler = (e: Event) => cb((e as CustomEvent<string>).detail);
  window.addEventListener(REVEAL_EVENT, handler);
  return () => window.removeEventListener(REVEAL_EVENT, handler);
}

export function fixSelector(id: string): string {
  const escaped = typeof CSS !== 'undefined' && CSS.escape ? CSS.escape(id) : id.replace(/["\\]/g, '\\$&');
  return `[data-fix-id="${escaped}"]`;
}

function prefersReducedMotion(): boolean {
  return typeof window !== 'undefined' && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
}

function laidOut(el: HTMLElement): boolean {
  return el.getClientRects().length > 0;
}

/** Show one rendered element: open its folds, scroll, focus, highlight. True when found. */
export function revealNow(id: string, root: ParentNode = document, isShown: (el: HTMLElement) => boolean = laidOut): boolean {
  // A place that answers to several ids (the open frame: the failed one, the changed one) lists them in `data-fix-also`.
  const node = root.querySelector<HTMLElement>(`${fixSelector(id)}, [data-fix-also~="${id.replace(/["\\]/g, '\\$&')}"]`);
  if (!node) return false;
  for (let el: HTMLElement | null = node; el; el = el.parentElement) {
    if (el instanceof HTMLDetailsElement && !el.open) el.open = true;
  }
  // Still inside a closed tab: not shown yet (the step's tab opens on the next announcement).
  if (!isShown(node)) return false;
  // Hidden tab panels and folds may need a frame to lay out before scrolling.
  node.scrollIntoView?.({
    behavior: prefersReducedMotion() ? 'auto' : 'smooth',
    // A panel taller than the screen shows from its top, not from its middle.
    block: node.offsetHeight > window.innerHeight * 0.7 ? 'start' : 'center',
  });
  const focusable = node.matches('input,select,textarea,button,[tabindex]')
    ? node
    : node.querySelector<HTMLElement>('input,select,textarea,button,[tabindex]:not([tabindex="-1"])') ?? node;
  if (focusable === node && !node.hasAttribute('tabindex')) node.setAttribute('tabindex', '-1');
  focusable.focus?.({ preventScroll: true });
  node.setAttribute('data-fix-highlight', '');
  window.setTimeout(() => node.removeAttribute('data-fix-highlight'), HIGHLIGHT_MS);
  return true;
}

/**
 * Announce the id, then try until the element is there (the stage may still be loading).
 * Resolves true when shown, false when it never appeared.
 */
export function revealWhenReady(id: string, waitMs = WAIT_MS, isShown?: (el: HTMLElement) => boolean): Promise<boolean> {
  if (typeof window === 'undefined') return Promise.resolve(false);
  const announce = () => window.dispatchEvent(new CustomEvent<string>(REVEAL_EVENT, { detail: id }));
  announce();
  const started = Date.now();
  return new Promise((resolve) => {
    const tick = () => {
      if (revealNow(id, document, isShown)) {
        // The step may have mounted between the last announcement and now; it then still has to open the right shot.
        announce();
        return resolve(true);
      }
      // The step may have mounted or loaded its rows since: ask it again to open the right tab.
      announce();
      if (Date.now() - started > waitMs) return resolve(false);
      window.setTimeout(tick, 120);
    };
    // One frame first, so a tab opened by the announcement has rendered.
    window.requestAnimationFrame ? window.requestAnimationFrame(tick) : window.setTimeout(tick, 0);
  });
}
