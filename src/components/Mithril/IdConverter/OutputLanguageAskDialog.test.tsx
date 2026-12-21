// @vitest-environment jsdom
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { LanguageProvider } from "@/contexts/LanguageContext";
import { translate } from "@/lib/i18n";
import { OutputLanguageAskDialog } from "./OutputLanguageAskDialog";

const t = (key: Parameters<typeof translate>[0]) => translate(key, "ko");

const open = (stored?: "ko" | "en") => {
  const onAnswer = vi.fn();
  render(
    <LanguageProvider>
      <OutputLanguageAskDialog open stored={stored} onAnswer={onAnswer} />
    </LanguageProvider>
  );
  return onAnswer;
};

afterEach(cleanup);

describe("OutputLanguageAskDialog (#1122)", () => {
  it("preselects Korean", () => {
    open();
    expect(document.activeElement?.textContent).toBe(t("mithril_output_language_ask_ko"));
  });

  it.each([
    ["mithril_output_language_ask_ko", "ko"],
    ["mithril_output_language_ask_en", "en"],
    ["mithril_projects_close", null],
  ] as const)("%s answers %s", (label, answer) => {
    const onAnswer = open();
    fireEvent.click(screen.getByRole("button", { name: t(label) }));
    expect(onAnswer).toHaveBeenCalledWith(answer);
  });

  it("Escape answers nothing", () => {
    const onAnswer = open();
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(onAnswer).toHaveBeenCalledWith(null);
  });

  it.each([
    ["ko", "mithril_output_language_keep_ko", "ko", "mithril_output_language_switch_en", "en"],
    ["en", "mithril_output_language_keep_en", "en", "mithril_output_language_switch_ko", "ko"],
  ] as const)("stored %s: preselects keeping it, or switches (#1148)", (stored, keep, kept, change, changed) => {
    const onAnswer = open(stored);
    expect(screen.getByText(t(`mithril_output_language_mismatch_${stored}_body`))).toBeTruthy();
    expect(document.activeElement?.textContent).toBe(t(keep));
    fireEvent.click(screen.getByRole("button", { name: t(keep) }));
    expect(onAnswer).toHaveBeenLastCalledWith(kept);
    fireEvent.click(screen.getByRole("button", { name: t(change) }));
    expect(onAnswer).toHaveBeenLastCalledWith(changed);
  });
});
