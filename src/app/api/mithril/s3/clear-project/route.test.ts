import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

/** M1 U3 (security): clearing a project's files (all of them, a conversion's too) is for its owner or an admin. */
const mockSession = vi.fn();
const mockCanWrite = vi.fn();
const mockSend = vi.fn();
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));
vi.mock("@/utils/s3", () => ({ s3Client: { send: (cmd: unknown) => mockSend(cmd) } }));
vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockSession() }));
vi.mock("@/lib/projectAccess", () => ({ canWriteProject: (user: unknown, projectId: unknown) => mockCanWrite(user, projectId) }));

async function clear(body: Record<string, unknown>) {
  vi.stubEnv("NEXT_PUBLIC_AWS_BUCKET_NAME", "test-bucket");
  vi.resetModules();
  const { DELETE } = await import("./route");
  const response = await DELETE(
    new NextRequest("http://localhost/api/mithril/s3/clear-project", { method: "DELETE", body: JSON.stringify(body) })
  );
  return { status: response.status, data: await response.json() };
}

beforeEach(() => {
  for (const mock of [mockSession, mockCanWrite, mockSend]) mock.mockReset();
  mockSession.mockResolvedValue({ userId: "u1", role: "user" });
  mockCanWrite.mockResolvedValue(true);
  mockSend.mockResolvedValue({ Contents: [] });
});

describe("DELETE /api/mithril/s3/clear-project", () => {
  it("the owner may clear the project's files", async () => {
    const { status, data } = await clear({ projectId: "p1" });
    expect(status).toBe(200);
    expect(data.success).toBe(true);
    expect(mockCanWrite).toHaveBeenCalledWith({ userId: "u1", role: "user" }, "p1");
    expect(mockSend).toHaveBeenCalled();
  });

  it("another user's project is refused, and nothing is listed or deleted", async () => {
    mockCanWrite.mockResolvedValue(false);
    const { status, data } = await clear({ projectId: "p1" });
    expect(status).toBe(403);
    expect(data).toMatchObject({ success: false, deletedCount: 0 });
    expect(mockSend).not.toHaveBeenCalled();
  });

  it("without a session nothing is listed or deleted", async () => {
    mockSession.mockResolvedValue(null);
    expect((await clear({ projectId: "p1" })).status).toBe(401);
    expect(mockSend).not.toHaveBeenCalled();
    expect(mockCanWrite).not.toHaveBeenCalled();
  });
});
