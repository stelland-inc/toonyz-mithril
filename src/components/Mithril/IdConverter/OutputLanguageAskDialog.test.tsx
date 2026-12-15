// @vitest-environment jsdom
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { LanguageProvider } from "@/contexts/LanguageContext";
import { translate } from "@/lib/i18n";
import { OutputLanguageAskDialog } from "./OutputLanguageAskDialog";

const t = (key: Parameters<typeof translate>[0]) => translate(key, "ko");

const open = () => {
  const onAnswer = vi.fn();
  render(
    <LanguageProvider>
      <OutputLanguageAskDialog open onAnswer={onAnswer} />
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
});
