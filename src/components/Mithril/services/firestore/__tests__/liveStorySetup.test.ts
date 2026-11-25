/**
 * UX follow-ups to the final E2E (21 Nov): an open Script page follows Story setup live.
 * - subscribeToStorySource: the chapter and split docs, so a part rebuilt after "Apply changes" reaches the page.
 * - subscribeToPipelineSettings: the saved settings, so a change made in another tab reaches the page.
 * Both report only changes the server has confirmed (a pending local write is not a saved value, audit F8).
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

type Listener = (snap: { exists: () => boolean; data: () => unknown; metadata: { hasPendingWrites: boolean } }) => void;
const listeners = vi.hoisted(() => ({ byPath: new Map<string, (snap: unknown) => void>(), unsubscribed: [] as string[] }));
vi.mock("firebase/firestore", () => ({
  doc: (_db: unknown, ...path: string[]) => ({ path: path.join("/") }),
  getDoc: vi.fn(),
  setDoc: vi.fn(),
  deleteDoc: vi.fn(),
  deleteField: vi.fn(),
  Timestamp: { now: () => ({}) },
  onSnapshot: (ref: { path: string }, cb: (snap: unknown) => void) => {
    listeners.byPath.set(ref.path, cb);
    return () => listeners.unsubscribed.push(ref.path);
  },
}));
vi.mock("@/lib/firestore", () => ({ db: {} }));

import { subscribeToStorySource } from "../storySource";
import { subscribeToPipelineSettings } from "../pipelineSettings";

const snap = (data: unknown, pending = false) => ({
  exists: () => data !== null,
  data: () => data,
  metadata: { hasPendingWrites: pending },
});
const fire = (path: string, data: unknown, pending = false) => (listeners.byPath.get(path) as Listener)(snap(data, pending));

beforeEach(() => {
  listeners.byPath.clear();
  listeners.unsubscribed.length = 0;
});

describe("subscribeToStorySource", () => {
  it("reports later server changes of the chapter or the split, not the first read or a pending write", () => {
    const onChange = vi.fn();
    const stop = subscribeToStorySource("p1", onChange);
    fire("projects/p1/chapter/data", { content: "OLD" });
    fire("projects/p1/storySplits/data", { parts: [] });
    expect(onChange).not.toHaveBeenCalled();

    fire("projects/p1/chapter/data", null); // removed at Apply
    fire("projects/p1/chapter/data", { content: "NEW" }, true); // local, not yet saved
    fire("projects/p1/chapter/data", { content: "NEW" }); // rebuilt by the analysis
    fire("projects/p1/storySplits/data", { parts: [{ text: "NEW" }] });
    expect(onChange).toHaveBeenCalledTimes(3);

    stop();
    expect(listeners.unsubscribed.sort()).toEqual(["projects/p1/chapter/data", "projects/p1/storySplits/data"]);
  });
});

describe("subscribeToPipelineSettings", () => {
  it("passes on saved settings only (as getPipelineSettings reads them), and an empty object when there are none", () => {
    const onChange = vi.fn();
    subscribeToPipelineSettings("p1", onChange);
    fire("projects/p1/settings/pipeline", { targetDuration: "60s" });
    fire("projects/p1/settings/pipeline", { targetDuration: "30s" }, true);
    fire("projects/p1/settings/pipeline", { targetDuration: "30s" });
    fire("projects/p1/settings/pipeline", null);
    expect(onChange.mock.calls).toEqual([[{ targetDuration: "60s" }], [{ targetDuration: "30s" }], [{}]]);
  });
});
