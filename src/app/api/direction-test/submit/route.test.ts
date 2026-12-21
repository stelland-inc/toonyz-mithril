import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const mockGetCurrentSession = vi.fn();
const mockFetch = vi.fn();
const mockResolve = vi.fn();

vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockGetCurrentSession() }));
vi.mock("@/lib/s3/uploadDataUrl", () => ({ resolveImageUrl: (...a: unknown[]) => mockResolve(...a) }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

import { POST } from "./route";

const post = (body: unknown) =>
  POST(new NextRequest("http://localhost/api/direction-test/submit", { method: "POST", body: JSON.stringify(body) }));

const BODY = {
  startImageUrl: "data:image/jpeg;base64,AAA",
  referenceImageUrls: ["data:image/jpeg;base64,BBB"],
  prompt: "p",
  duration: 5,
  aspectRatio: "16:9",
};

beforeEach(() => {
  mockGetCurrentSession.mockReset();
  mockGetCurrentSession.mockResolvedValue({ userId: "u1", email: "a@b.c", role: "user" });
  mockFetch.mockReset();
  mockResolve.mockReset();
  mockResolve.mockImplementation(async (u: string, prefix: string) => `${prefix}|${u}`);
  vi.stubGlobal("fetch", mockFetch);
});

describe("direction-test submit proxy", () => {
  it("refuses without a session", async () => {
    mockGetCurrentSession.mockResolvedValue(null);
    expect((await post(BODY)).status).toBe(401);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("uploads under the caller's prefix and forwards with the caller's identity", async () => {
    mockFetch.mockResolvedValue({ ok: true, status: 200, text: async () => JSON.stringify({ job_id: "j1", status: "pending", created_at: "t" }) });
    const res = await post(BODY);
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ jobId: "j1", status: "pending", createdAt: "t" });
    expect(mockResolve.mock.calls.every((c) => c[1] === "mithril/direction-test/u1")).toBe(true);
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toBe("http://mock-backend/api/v1/direction-test/submit");
    expect(init.headers["X-User-Id"]).toBe("u1");
    expect(init.headers["X-Internal-Secret"]).toBe("test-secret");
    const sent = JSON.parse(init.body);
    expect(sent).toEqual({
      start_image_url: "mithril/direction-test/u1|data:image/jpeg;base64,AAA",
      reference_image_urls: ["mithril/direction-test/u1|data:image/jpeg;base64,BBB"],
      prompt: "p",
      duration: 5,
      aspect_ratio: "16:9",
    });
  });

  it("passes a backend 402 through with its detail", async () => {
    const detail = { code: "insufficient_balance", message: "Balance too low", balanceUsd: 0.1, estimateUsd: 0.6, committedUsd: 0 };
    mockFetch.mockResolvedValue({ ok: false, status: 402, text: async () => JSON.stringify({ detail }) });
    const res = await post(BODY);
    expect(res.status).toBe(402);
    expect(await res.json()).toEqual({ error: "Balance too low", detail });
  });
});
