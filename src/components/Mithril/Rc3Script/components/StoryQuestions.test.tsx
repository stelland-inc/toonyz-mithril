// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { LanguageProvider } from "@/contexts/LanguageContext";
import { interpolate, translate } from "@/lib/i18n";
import type { StoryQuestion } from "../utils/storyQuestions";
import { StoryQuestions } from "./StoryQuestions";
import { LeftOutPanel } from "./LeftOutPanel";

const t = (key: Parameters<typeof translate>[0]) => translate(key, "ko");
const narration: StoryQuestion = { kind: "narration", count: 3, example: "He has no idea." };
const length: StoryQuestion = { kind: "length", targetSec: 60, advisedSec: 92, basis: { from: "script", lowSec: 86, highSec: 98 } };
const show = (node: React.ReactNode) => render(<LanguageProvider>{node}</LanguageProvider>);
afterEach(cleanup);

describe("StoryQuestions", () => {
  it("asks each question with its two answers and what is lost", () => {
    const onAnswer = vi.fn();
    show(<StoryQuestions questions={[narration, length]} onAnswer={onAnswer} asked={false} />);
    const first = screen.getByTestId("story-question-narration");
    expect(first.textContent).toContain("He has no idea.");
    expect(first.textContent).toContain(t("rc3_ask_narration_lost"));
    const second = screen.getByTestId("story-question-length");
    expect(second.textContent).toContain(interpolate(t("rc3_ask_length_script"), { low: 86, high: 98, target: 60 }));
    expect(second.textContent).toContain(t("rc3_ask_length_lost"));
    fireEvent.click(screen.getByRole("button", { name: interpolate(t("rc3_ask_length_yes"), { sec: 92 }) }));
    fireEvent.click(screen.getByRole("button", { name: t("rc3_ask_narration_no") }));
    expect(onAnswer.mock.calls).toEqual([[length, true], [narration, false]]);
    expect(screen.queryByTestId("story-questions-waiting")).toBeNull();
  });
  it("says the script waits only once it was asked for, and nothing without a question", () => {
    show(<StoryQuestions questions={[narration]} onAnswer={vi.fn()} asked />);
    expect(screen.getByTestId("story-questions-waiting").textContent).toBe(t("rc3_ask_answer_first"));
    cleanup();
    show(<StoryQuestions questions={[]} onAnswer={vi.fn()} asked />);
    expect(screen.queryByTestId("story-questions")).toBeNull();
  });
});

describe("LeftOutPanel", () => {
  it("shows the first few lines and counts the rest", () => {
    const lines = ["a one", "b two", "c three", "d four", "e five", "f six"];
    show(<LeftOutPanel found={{ parts: [], lines, thoughts: [], unsettled: [], important: false }} />);
    const block = screen.getByTestId("left-out-lines");
    expect(block.textContent).toContain("d four");
    expect(block.textContent).not.toContain("e five");
    expect(block.textContent).toContain(interpolate(t("rc3_left_out_more"), { n: 2 }));
  });
  it("is not there when nothing is left out", () => {
    show(<LeftOutPanel found={{ parts: [], lines: [], thoughts: [], unsettled: [], important: false }} />);
    expect(screen.queryByTestId("left-out")).toBeNull();
  });
});
