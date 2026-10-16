"use client";

import { useEffect, useRef, type ComponentType } from "react";
import { StageSidebarGate } from "./StageSidebarContext";

/** The hub's three sheet stages, in the order they are drawn: characters, items, backgrounds. */
export const CHARACTER_HUB_SECTION_IDS = [3, 5, 6] as const;

interface Props {
  currentStage: number;
  /** Stage component per hub stage id (the character, item and background screens for this project type). */
  components: Partial<Record<number, ComponentType>>;
}

/** The section that is on screen (the page also renders a hidden mobile copy with the same ids). */
function visibleSection(stage: number): HTMLElement | null {
  const matches = Array.from(document.querySelectorAll<HTMLElement>(`[id="hub-section-${stage}"]`));
  return matches.find((el) => el.getBoundingClientRect().height > 0) ?? null;
}

/**
 * The character, item and background screens one under the other, each fully working (its own header, buttons
 * and cards), so one scroll covers the whole design set. The sidebar tab only decides which screen is scrolled
 * to the top; the other two stay one scroll away. Only the screen being shown owns the sidebar slot, so the
 * three do not pile their controls into it.
 */
export default function CharacterHubStack({ currentStage, components }: Props) {
  const lastScrolled = useRef<number | null>(null);

  // On a tab change, and once more shortly after: the screens load their data a moment after mounting.
  useEffect(() => {
    if (lastScrolled.current === currentStage) return;
    lastScrolled.current = currentStage;
    const go = () => visibleSection(currentStage)?.scrollIntoView({ block: "start" });
    go();
    const t1 = window.setTimeout(go, 350);
    const t2 = window.setTimeout(go, 1200);
    return () => {
      window.clearTimeout(t1);
      window.clearTimeout(t2);
    };
  }, [currentStage]);

  return (
    <div className="space-y-10">
      {CHARACTER_HUB_SECTION_IDS.map((stage) => {
        const Component = components[stage];
        if (!Component) return null;
        return (
          <section key={stage} id={`hub-section-${stage}`} className="scroll-mt-2 border-b border-white/[0.08] pb-10 last:border-b-0 last:pb-0">
            <StageSidebarGate active={stage === currentStage}>
              <Component />
            </StageSidebarGate>
          </section>
        );
      })}
    </div>
  );
}
