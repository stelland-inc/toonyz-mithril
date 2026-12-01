import { beforeEach, describe, expect, it, vi } from "vitest";

/** M1 U3 (security): the server-side check of the page's own rule, an admin or the project's owner. */
const projects = new Map<string, Record<string, unknown>>();
const reads: string[] = [];
vi.mock("@/lib/firestore", () => ({ db: { name: "db" } }));
vi.mock("firebase/firestore", () => ({
  doc: (_db: unknown, collection: string, id: string) => ({ path: `${collection}/${id}`, id }),
  getDoc: async (ref: { path: string; id: string }) => {
    reads.push(ref.path);
    const data = projects.get(ref.id);
    return { exists: () => data !== undefined, data: () => data };
  },
}));

import { canWriteProject } from "./projectAccess";

beforeEach(() => {
  projects.clear();
  reads.length = 0;
  projects.set("p1", { ownerId: "u1" });
  projects.set("legacy", { ownerId: "" });
  projects.set("noowner", {});
});

describe("canWriteProject", () => {
  it("the owner may", async () => {
    expect(await canWriteProject({ userId: "u1", role: "user" }, "p1")).toBe(true);
    expect(reads).toEqual(["projects/p1"]);
  });

  it("another user may not", async () => {
    expect(await canWriteProject({ userId: "u2", role: "user" }, "p1")).toBe(false);
    expect(await canWriteProject({ userId: "u2" }, "p1")).toBe(false);
  });

  it("an admin may, on any project that exists", async () => {
    expect(await canWriteProject({ userId: "a1", role: "admin" }, "p1")).toBe(true);
    expect(await canWriteProject({ userId: "a1", role: "admin" }, "legacy")).toBe(true);
  });

  it("a project with no owner is the admins' only, as on the page", async () => {
    expect(await canWriteProject({ userId: "", role: "user" }, "legacy")).toBe(false);
    expect(await canWriteProject({ userId: "", role: "user" }, "noowner")).toBe(false);
    expect(await canWriteProject({ userId: "u1", role: "user" }, "noowner")).toBe(false);
  });

  it("a project that does not exist is no one's, an admin's neither", async () => {
    expect(await canWriteProject({ userId: "u1", role: "user" }, "missing")).toBe(false);
    expect(await canWriteProject({ userId: "a1", role: "admin" }, "missing")).toBe(false);
  });

  it("an owner of another kind is no owner", async () => {
    projects.set("odd", { ownerId: ["u1"] });
    expect(await canWriteProject({ userId: "u1", role: "user" }, "odd")).toBe(false);
  });

  it.each([undefined, null, 3, "", "p/1", "p.1", "../p1", "p1 ", "a".repeat(129)])(
    "an ID that is no project ID is refused without a read: %s",
    async (projectId) => {
      expect(await canWriteProject({ userId: "a1", role: "admin" }, projectId)).toBe(false);
      expect(reads).toEqual([]);
    }
  );
});
