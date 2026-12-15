/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { FrameReasonsList } from "./FrameReasonsList";

vi.mock("@/contexts/LanguageContext", () => ({ useLanguage: () => ({ t: (key: string) => key }) }));

afterEach(cleanup);

const reason = (code: string, detail: string, kind?: string) => ({ code, detail, source: "x", ...(kind ? { kind } : {}) });

describe("FrameReasonsList", () => {
  it("shows one sentence per kind of reason, the cost, and the raw text only under Details", () => {
    render(
      <FrameReasonsList
        testId="reasons"
        reasons={[
          reason("VISUAL_QA_HARD_FINDING", "ten people", "crowd"),
          reason("ENV_TRACE_ERROR", "boom"),
          reason("ENV_TRACE_WARNING", "odd"),
        ]}
      />
    );
    expect(screen.getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      "rc3_frame_reason_crowd",
      "rc3_frame_reason_record",
    ]);
    expect(screen.getByText("rc3_frame_reasons_cost")).toBeTruthy();
    expect(screen.queryByText("ten people")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "rc3_frame_reasons_details" }));
    expect(screen.getByText("ten people")).toBeTruthy();
  });

  it("shows nothing with no reason", () => {
    render(<FrameReasonsList testId="reasons" reasons={[]} />);
    expect(screen.queryByTestId("reasons")).toBeNull();
  });
});
