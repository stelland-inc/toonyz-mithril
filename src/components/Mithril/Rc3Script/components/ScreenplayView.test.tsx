// @vitest-environment jsdom
/* eslint-disable mithril/no-raw-hangul -- synthetic script data, not UI copy */
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import { LanguageProvider } from "@/contexts/LanguageContext";
import { interpolate, translate } from "@/lib/i18n";
import { ScreenplayView } from "./ScreenplayView";
import type { IdConverterEntity } from "../../services/firestore/types";

/** Step 2 UX: the Screenplay tab set as a screenplay from the script's own scenes and lines. */

const t = (key: Parameters<typeof translate>[0]) => translate(key, "ko");

const script = {
  scenes: [
    {
      scene_id: "S01",
      location_ref: "L_STATION",
      time_context: "비 내리는 밤",
      purpose: "서윤이 이상한 방송을 듣는다.",
      estimated_duration_sec: 14.4,
      beats: [
        { beat_id: "S01_B01", kind: "action", text: "역무실의 모니터가 깜박인다.", actor_refs: ["C_SEOYUN"], delivery: "visual" },
        { beat_id: "S01_B02", kind: "reaction", text: "서윤이 고개를 든다.", actor_refs: ["C_SEOYUN"], delivery: "visual" },
        { beat_id: "S01_B03", kind: "dialogue", text: "누구세요?", actor_refs: ["C_SEOYUN"], delivery: "spoken" },
        { beat_id: "S01_B04", kind: "dialogue", text: "0번 승강장입니다.", actor_refs: ["C_VOICE"], delivery: "voiceover" },
      ],
    },
    { scene_id: "S02", location_ref: "L_OLD_PLATFORM", time_context: "", beats: [{ beat_id: "S02_B01", kind: "dialogue", text: "…", actor_refs: [], delivery: "spoken" }] },
  ],
};
const storyPack = { entities: [{ entity_id: "C_SEOYUN", display_name: "서윤" }, { entity_id: "C_VOICE", display_name: "안내 방송" }] };
const glossary = [{ name: "역", type: "LOCATION", variants: [{ id: "L_STATION" }] }] as unknown as IdConverterEntity[];

const renderView = (s: unknown = script) =>
  render(
    <LanguageProvider>
      <ScreenplayView script={s as never} storyPack={storyPack as never} glossary={glossary} fallback={<pre>RAW TEXT</pre>} />
    </LanguageProvider>
  );

afterEach(cleanup);

describe("ScreenplayView", () => {
  it("heads each scene with its number, place (by name), time, purpose and length", () => {
    renderView();
    expect(screen.getByText(interpolate(t("rc3_screenplay_meta"), { scenes: "2", lines: "5" }))).toBeTruthy();
    const first = screen.getByTestId("screenplay-scene-S01");
    expect(within(first).getByText(interpolate(t("rc3_script_edit_scene"), { n: "1" }))).toBeTruthy();
    expect(within(first).getByTestId("screenplay-slug").textContent).toBe("역 — 비 내리는 밤");
    expect(within(first).getByText("서윤이 이상한 방송을 듣는다.")).toBeTruthy();
    expect(within(first).getByText(interpolate(t("rc3_screenplay_duration"), { n: "14" }))).toBeTruthy();
    // A place the glossary does not name is spelled from its id; no time, no dash.
    expect(within(screen.getByTestId("screenplay-scene-S02")).getByTestId("screenplay-slug").textContent).toBe("Old Platform");
  });

  it("sets action, reaction and dialogue apart, with speakers by name and voice-over marked", () => {
    renderView();
    const line = (id: string) => document.querySelector(`[data-beat-id="${id}"]`) as HTMLElement;
    expect(line("S01_B01").dataset.kind).toBe("action");
    expect(line("S01_B02").querySelector("p")!.className).toContain("italic");
    expect(line("S01_B03").dataset.kind).toBe("dialogue");
    expect(line("S01_B03").textContent).toContain("서윤");
    expect(line("S01_B04").textContent).toContain("안내 방송");
    expect(line("S01_B04").textContent).toContain(t("rc3_screenplay_voiceover"));
    expect(line("S01_B03").textContent).not.toContain(t("rc3_screenplay_voiceover"));
    expect(line("S02_B01").textContent).toContain(t("rc3_screenplay_unknown_speaker"));
    // No raw speaker IDs on the page.
    expect(screen.getByTestId("screenplay").textContent).not.toContain("C_SEOYUN");
  });

  it("falls back to the plain text when the script has no scenes", () => {
    renderView({ scenes: [] });
    expect(screen.getByText("RAW TEXT")).toBeTruthy();
    expect(screen.queryByTestId("screenplay")).toBeNull();
    cleanup();
    renderView(null);
    expect(screen.getByText("RAW TEXT")).toBeTruthy();
  });
});
