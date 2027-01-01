// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { translate } from "@/lib/i18n";
import type { Rc3AudioQa } from "../../services/firestore/types";
import { AudioQaLine } from "./AudioQaLine";

const lang = vi.hoisted(() => ({ current: "en" }));
vi.mock("@/contexts/LanguageContext", () => ({
  useLanguage: () => ({ t: (key: string) => translate(key as never, lang.current as never), language: lang.current }),
}));

const qa = (level: "ok" | "warn") =>
  ({
    checks: [{ kind: "mouth", level, value: 1.42, target: null, message: "m", action: null }],
    level, measuredAt: "", tool: "", calibrated: false,
  }) as unknown as Rc3AudioQa;

describe("AudioQaLine", () => {
  it("says in plain words how far a voice is from its mouth", () => {
    lang.current = "en";
    const { unmount } = render(<AudioQaLine qa={qa("warn")} testId="qa" />);
    expect(screen.getByTestId("qa").textContent).toContain("the voice is 1.4 s off the mouth");
    unmount();
    lang.current = "ko";
    render(<AudioQaLine qa={qa("warn")} testId="qa" />);
    // eslint-disable-next-line mithril/no-raw-hangul -- the words the Korean screen must show
    expect(screen.getByTestId("qa").textContent).toContain("목소리가 입 모양과 1.4초 어긋남");
  });

  it("says nothing about a voice that meets its mouth", () => {
    lang.current = "en";
    render(<AudioQaLine qa={qa("ok")} testId="qa" />);
    expect(screen.getByTestId("qa").textContent).not.toContain("mouth");
  });
});
