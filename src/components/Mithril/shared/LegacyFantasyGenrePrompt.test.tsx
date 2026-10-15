// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, fireEvent, cleanup } from "@testing-library/react";
import { LanguageProvider } from "@/contexts/LanguageContext";

let mockGenreHint: string | undefined;
const mockSetPipelineSettings = vi.fn(async () => {});
vi.mock("../MithrilContext", () => ({
  useMithril: () => ({
    currentProjectId: "project-1",
    pipelineSettings: { genreHint: mockGenreHint },
    setPipelineSettings: mockSetPipelineSettings,
  }),
}));

// eslint-disable-next-line import/first -- must follow the vi.mock call above
import LegacyFantasyGenrePrompt from "./LegacyFantasyGenrePrompt";

function renderPrompt() {
  return render(
    <LanguageProvider>
      <LegacyFantasyGenrePrompt />
    </LanguageProvider>,
  );
}

describe("LegacyFantasyGenrePrompt", () => {
  afterEach(() => {
    cleanup();
    mockSetPipelineSettings.mockClear();
  });

  it.each([["romance"], ["Sci-Fi"], [""], [undefined], ["battle_fantasy"]])(
    "stays hidden for %s",
    (genre) => {
      mockGenreHint = genre;
      renderPrompt();
      expect(screen.queryAllByRole("button")).toHaveLength(0);
    },
  );

  it.each([
    [0, "romance_fantasy"],
    [1, "battle_fantasy"],
  ])("asks a legacy Fantasy project and saves button %i as %s", (index, expected) => {
    mockGenreHint = "Fantasy";
    renderPrompt();
    fireEvent.click(screen.getAllByRole("button")[index]);
    expect(mockSetPipelineSettings).toHaveBeenCalledWith({ genreHint: expected });
  });

  it("goes away on later without saving", () => {
    mockGenreHint = "fantasy";
    renderPrompt();
    fireEvent.click(screen.getAllByRole("button")[2]);
    expect(screen.queryAllByRole("button")).toHaveLength(0);
    expect(mockSetPipelineSettings).not.toHaveBeenCalled();
  });
});
