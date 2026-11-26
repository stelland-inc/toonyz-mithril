import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

/** M1 U3 (security): copying a project's files is only between two projects the user owns (or as an admin). */
const mockSession = vi.fn();
const mockCanWrite = vi.fn();
const mockSend = vi.fn();
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));
vi.mock("@/utils/s3", () => ({ s3Client: { send: (cmd: unknown) => mockSend(cmd) } }));
vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockSession() }));
vi.mock("@/lib/projectAccess", () => ({ canWriteProject: (user: unknown, projectId: unknown) => mockCanWrite(user, projectId) }));

async function copy(body: Record<string, unknown>) {
  vi.stubEnv("NEXT_PUBLIC_AWS_BUCKET_NAME", "test-bucket");
  vi.resetModules();
  const { POST } = await import("./route");
  const response = await POST(
    new NextRequest("http://localhost/api/mithril/s3/copy-project", { method: "POST", body: JSON.stringify(body) })
  );
  return { status: response.status, data: await response.json() };
}

const OWNED = new Set(["mine", "my-copy"]);

beforeEach(() => {
  for (const mock of [mockSession, mockCanWrite, mockSend]) mock.mockReset();
  mockSession.mockResolvedValue({ userId: "u1", role: "user" });
  mockCanWrite.mockImplementation(async (_user: unknown, projectId: string) => OWNED.has(projectId));
  mockSend.mockResolvedValue({ Contents: [] });
});

describe("POST /api/mithril/s3/copy-project", () => {
  it("between two of the user's projects, the files are copied", async () => {
    const { status, data } = await copy({ sourceProjectId: "mine", destinationProjectId: "my-copy" });
    expect(status).toBe(200);
    expect(data.success).toBe(true);
    expect(mockCanWrite.mock.calls.map((c) => c[1]).sort()).toEqual(["mine", "my-copy"]);
  });

  it.each([
    ["into another user's project", { sourceProjectId: "mine", destinationProjectId: "victim" }],
    ["out of another user's project", { sourceProjectId: "victim", destinationProjectId: "my-copy" }],
    ["between two other users' projects", { sourceProjectId: "victim", destinationProjectId: "other" }],
  ])("%s is refused, and nothing is listed or copied", async (_, body) => {
    const { status, data } = await copy(body);
    expect(status).toBe(403);
    expect(data).toMatchObject({ success: false, copiedCount: 0 });
    expect(mockSend).not.toHaveBeenCalled();
  });

  it("without a session nothing is listed or copied", async () => {
    mockSession.mockResolvedValue(null);
    expect((await copy({ sourceProjectId: "mine", destinationProjectId: "my-copy" })).status).toBe(401);
    expect(mockSend).not.toHaveBeenCalled();
    expect(mockCanWrite).not.toHaveBeenCalled();
  });
});
