import { beforeEach, describe, expect, it, vi } from "vitest";

/** R-1: a root-level video file is the project's only if one of the project's own jobs (job_queue) made it. */
const getDocs = vi.fn();
const where = vi.fn((field: string, op: string, value: unknown) => ({ field, op, value }));

vi.mock("@/lib/firestore", () => ({ db: {} }));
vi.mock("firebase/firestore", () => ({
  collection: (_db: unknown, name: string) => ({ name }),
  query: (ref: { name: string }, filter: { field: string; op: string; value: unknown }) => ({ ref, filter }),
  where: (field: string, op: string, value: unknown) => where(field, op, value),
  getDocs: (q: unknown) => getDocs(q),
}));

import { videoFilesOfProject } from "./videoFileAccess";

type Job = { project_id?: unknown; s3_file_name?: unknown };
const snapshot = (jobs: Job[]) => ({ docs: jobs.map((data) => ({ data: () => data })) });

beforeEach(() => {
  getDocs.mockReset();
  where.mockClear();
});

describe("videoFilesOfProject", () => {
  it("keeps only the files made by the project's own jobs", async () => {
    getDocs.mockResolvedValue(
      snapshot([
        { project_id: "p1", s3_file_name: "sora_1.mp4" },
        { project_id: "p2", s3_file_name: "sora_2.mp4" },
        { project_id: "p1", s3_file_name: "sora_9.mp4" }, // not asked for
        { project_id: "p1" }, // no file
      ]),
    );
    const owned = await videoFilesOfProject("p1", ["sora_1.mp4", "sora_2.mp4", "sora_3.mp4"]);
    expect([...owned]).toEqual(["sora_1.mp4"]);
    expect(where).toHaveBeenCalledWith("s3_file_name", "in", ["sora_1.mp4", "sora_2.mp4", "sora_3.mp4"]);
    const [q] = getDocs.mock.calls[0] as [{ ref: { name: string } }];
    expect(q.ref.name).toBe("job_queue");
  });

  it("asks in chunks of 30 (Firestore's in-filter limit) and asks once per name", async () => {
    getDocs.mockResolvedValue(snapshot([]));
    const names = Array.from({ length: 65 }, (_, i) => `sora_${i}.mp4`);
    await videoFilesOfProject("p1", [...names, names[0]]);
    expect(getDocs).toHaveBeenCalledTimes(3);
    expect(where.mock.calls.map((c) => (c[2] as string[]).length)).toEqual([30, 30, 5]);
  });

  it("asks nothing for no names", async () => {
    expect([...(await videoFilesOfProject("p1", []))]).toEqual([]);
    expect(getDocs).not.toHaveBeenCalled();
  });

  it("does not take a project ID of another type as a match", async () => {
    getDocs.mockResolvedValue(snapshot([{ project_id: ["p1"], s3_file_name: "sora_1.mp4" }]));
    expect([...(await videoFilesOfProject("p1", ["sora_1.mp4"]))]).toEqual([]);
  });
});
