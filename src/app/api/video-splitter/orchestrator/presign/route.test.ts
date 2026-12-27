/**
 * @vitest-environment node
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const mockSession = vi.fn();
const mockCanWrite = vi.fn();
const mockSign = vi.fn();

vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockSession() }));
vi.mock("@/lib/projectAccess", () => ({ canWriteProject: (u: unknown, p: unknown) => mockCanWrite(u, p) }));
vi.mock("@/utils/s3", () => ({ s3Client: {} }));
vi.mock("@aws-sdk/s3-request-presigner", () => ({ getSignedUrl: () => mockSign() }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

const post = async () => {
  const { POST } = await import("./route");
  return POST(new NextRequest("http://localhost/p", { method: "POST", body: JSON.stringify({ projectId: "p1" }) }));
};

beforeEach(() => {
  vi.resetModules();
  vi.stubEnv("NEXT_PUBLIC_VIDEOS_CLOUDFRONT", "cdn.test");
  mockSession.mockReset().mockResolvedValue({ userId: "u1", role: "user" });
  mockCanWrite.mockReset().mockResolvedValue(true);
  mockSign.mockReset().mockResolvedValue("https://signed");
});

describe("video splitter presign", () => {
  it("401 without a session", async () => {
    mockSession.mockResolvedValue(null);
    expect((await post()).status).toBe(401);
    expect(mockSign).not.toHaveBeenCalled();
  });

  it("403 for a project the user may not write", async () => {
    mockCanWrite.mockResolvedValue(false);
    expect((await post()).status).toBe(403);
    expect(mockSign).not.toHaveBeenCalled();
  });

  it("200 with the upload link for the owner", async () => {
    const response = await post();
    expect(response.status).toBe(200);
    expect(await response.json()).toMatchObject({
      presignedUrl: "https://signed",
      s3VideoUrl: expect.stringMatching(/^https:\/\/cdn\.test\/projects\/p1\/source_clips\//),
    });
    expect(mockCanWrite).toHaveBeenCalledWith(expect.objectContaining({ userId: "u1" }), "p1");
  });
});
