// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { LanguageProvider } from "@/contexts/LanguageContext";
import { translate } from "@/lib/i18n";
import type { TimelineClip } from "./mockClips";
import { PREVIEW_BED_VOLUME, previewBedVolume } from "./musicBed";
import VideoTimelineEditor from "./VideoTimelineEditor";

const t = (key: Parameters<typeof translate>[0]) => translate(key, "ko");

const clip = (id: string, extra: Partial<TimelineClip> = {}): TimelineClip => ({
  id,
  s3ClipUrl: `https://cdn/${id}.mp4`,
  label: id,
  accentColor: "#fff",
  sourceDuration: 8,
  trimIn: 0,
  trimOut: 8,
  ...extra,
});

function renderEditor(props: Partial<React.ComponentProps<typeof VideoTimelineEditor>> = {}) {
  const onClipsChange = vi.fn();
  const view = render(
    <LanguageProvider>
      <VideoTimelineEditor
        initialClips={[clip("SH1"), clip("SH2", { musicMuted: true })]}
        onClipsChange={onClipsChange}
        {...props}
      />
    </LanguageProvider>
  );
  return { onClipsChange, ...view };
}

beforeEach(() => {
  vi.spyOn(window.HTMLMediaElement.prototype, "play").mockResolvedValue(undefined);
  vi.spyOn(window.HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("per-clip music switch (#1044 D9)", () => {
  it("is hidden while music is off (R1)", () => {
    renderEditor();
    expect(screen.queryAllByLabelText(t("video_timeline_music_clip"))).toHaveLength(0);
    expect(document.querySelector("audio")).toBeNull();
  });

  it("shows one switch per clip while music is on, pressed unless the clip is muted", () => {
    renderEditor({ musicEnabled: true });
    const switches = screen.getAllByLabelText(t("video_timeline_music_clip"));
    expect(switches).toHaveLength(2);
    expect(switches[0].getAttribute("aria-pressed")).toBe("true");
    expect(switches[1].getAttribute("aria-pressed")).toBe("false");
  });

  it("toggling commits musicMuted on that clip only, and a copy keeps it", () => {
    const { onClipsChange } = renderEditor({ musicEnabled: true });

    fireEvent.click(screen.getAllByLabelText(t("video_timeline_music_clip"))[0]);

    const last = onClipsChange.mock.calls.at(-1)![0] as TimelineClip[];
    expect(last.map((c) => [c.id, !!c.musicMuted])).toEqual([
      ["SH1", true],
      ["SH2", true],
    ]);

    fireEvent.click(screen.getAllByLabelText(t("video_timeline_duplicate"))[0]);
    const copied = onClipsChange.mock.calls.at(-1)![0] as TimelineClip[];
    expect(copied).toHaveLength(3);
    expect(copied[1].musicMuted).toBe(true);
  });
});

describe("preview bed (#1044 D8)", () => {
  it("plays the picked track under the clips at the bed volume", () => {
    renderEditor({ musicEnabled: true, musicUrl: "https://cdn/bed.mp3" });
    const audio = document.querySelector("audio") as HTMLAudioElement;
    expect(audio.getAttribute("src")).toBe("https://cdn/bed.mp3");
    expect(audio.volume).toBe(PREVIEW_BED_VOLUME);
  });

  it("starts and pauses the bed with the preview", () => {
    renderEditor({ musicEnabled: true, musicUrl: "https://cdn/bed.mp3" });
    const play = window.HTMLMediaElement.prototype.play as ReturnType<typeof vi.fn>;
    play.mockClear();
    act(() => {
      fireEvent.click(screen.getByLabelText(t("video_timeline_play")));
    });
    // video + bed
    expect(play.mock.instances.some((el) => (el as HTMLElement).tagName === "AUDIO")).toBe(true);
  });

  it("has no bed element without a track", () => {
    renderEditor({ musicEnabled: true, musicUrl: null });
    expect(document.querySelector("audio")).toBeNull();
  });

  it("previewBedVolume is 0 on a muted clip and the bed level otherwise", () => {
    expect(previewBedVolume(clip("a", { musicMuted: true }))).toBe(0);
    expect(previewBedVolume(clip("a"))).toBe(PREVIEW_BED_VOLUME);
    expect(previewBedVolume(undefined)).toBe(PREVIEW_BED_VOLUME);
  });
});
