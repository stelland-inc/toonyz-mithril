import { vi } from 'vitest';

/**
 * jsdom has no IntersectionObserver, and the RC3 pages now use the #804 reading layer (#1010),
 * which creates one when the UI language is Korean. Tests install this stub; `fireAll` simulates
 * the browser reporting every observed cell as on screen, which queues its reading translation.
 */
export class FakeIntersectionObserver {
  static instances: FakeIntersectionObserver[] = [];
  targets = new Set<Element>();

  constructor(private cb: IntersectionObserverCallback) {
    FakeIntersectionObserver.instances.push(this);
  }
  observe(el: Element) {
    this.targets.add(el);
  }
  unobserve(el: Element) {
    this.targets.delete(el);
  }
  disconnect() {
    this.targets.clear();
  }
  fire() {
    const entries = [...this.targets].map(
      (target) => ({ target, isIntersecting: true }) as IntersectionObserverEntry
    );
    if (entries.length) this.cb(entries, this as unknown as IntersectionObserver);
  }
  static fireAll() {
    for (const o of FakeIntersectionObserver.instances) o.fire();
  }
}

export function installFakeIntersectionObserver() {
  FakeIntersectionObserver.instances = [];
  vi.stubGlobal('IntersectionObserver', FakeIntersectionObserver);
}
