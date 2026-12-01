/** #1062: a split saved late by a cancelled job is not read back. */
import { beforeEach, describe, expect, it, vi } from "vitest";

const fs = vi.hoisted(() => ({ getDoc: vi.fn() }));
vi.mock("firebase/firestore", () => ({
  doc: vi.fn(),
  getDoc: fs.getDoc,
  setDoc: vi.fn(),
  deleteDoc: vi.fn(),
  arrayUnion: vi.fn(),
  Timestamp: { now: vi.fn() },
}));
vi.mock("@/lib/firestore", () => ({ db: {} }));

import { getStorySplits } from "../storySplitter";

const stored = (data: Record<string, unknown>) => fs.getDoc.mockResolvedValue({ exists: () => true, data: () => data });
const fetchMock = vi.fn();

beforeEach(() => {
  fetchMock.mockReset().mockResolvedValue(new Response(JSON.stringify({ status: "completed", parts: [{ text: "old" }] })));
  vi.stubGlobal("fetch", fetchMock);
});

describe("getStorySplits and cancelled jobs", () => {
  it("ignores what a cancelled job saved", async () => {
    stored({ jobId: "j1", cancelledJobIds: ["j1"], resultKey: "k", partsMetadata: [] });

    expect(await getStorySplits("p1")).toEqual({ cancelledJobIds: ["j1"] });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("still reads the result of a job that was not cancelled", async () => {
    stored({ jobId: "j2", cancelledJobIds: ["j1"] });

    expect((await getStorySplits("p1"))?.parts).toEqual([{ text: "old" }]);
  });

  it("keeps parts the page wrote itself", async () => {
    stored({ jobId: "j1", cancelledJobIds: ["j1"], parts: [{ text: "mine" }] });

    expect((await getStorySplits("p1"))?.parts).toEqual([{ text: "mine" }]);
  });
});
