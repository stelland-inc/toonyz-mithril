import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const mockGetCurrentSession = vi.fn();
const mockFetch = vi.fn();

vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockGetCurrentSession() }));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({ "X-Correlation-Id": "c1" }) }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

import { POST } from "./route";

const BODY = { projectId: "p1", runId: "r1", directionId: "d1", directionDigest: "dg" };
const post = (more: Record<string, string> = {}) =>
  new NextRequest("http://localhost/api/rc3-approvals/direction", {
    method: "POST",
    body: JSON.stringify({ ...BODY, ...more }),
  });

function backendReturns(data: unknown, status: number) {
  mockFetch.mockResolvedValue({ ok: status < 400, status, text: async () => JSON.stringify(data) });
}

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "true");
  mockGetCurrentSession.mockReset();
  mockGetCurrentSession.mockResolvedValue({ userId: "u1", email: "a@b.c", role: "user" });
  mockFetch.mockReset();
  vi.stubGlobal("fetch", mockFetch);
});

describe("S3-007 R-M1: the direction approval proxy passes the server's sheet refusals through", () => {
  it("relays a sheets_changed refusal with the sheets that changed", async () => {
    backendReturns(
      {
        detail: {
          code: "sheets_changed",
          message: "A sheet changed after this direction was made: CHAR:C_MINA",
          errors: [],
          repairs: {},
          sheets: ["CHAR:C_MINA", "BG:L_CAFE"],
        },
      },
      409
    );
    const res = await POST(post());
    expect(res.status).toBe(409);
    expect(await res.json()).toEqual({
      error: "A sheet changed after this direction was made: CHAR:C_MINA",
      code: "sheets_changed",
      errors: [],
      repairs: {},
      sheets: ["CHAR:C_MINA", "BG:L_CAFE"],
    });
  });

  it("relays sheets_unreadable with its 503", async () => {
    backendReturns({ detail: { code: "sheets_unreadable", message: "could not be checked", errors: [] } }, 503);
    const res = await POST(post());
    expect(res.status).toBe(503);
    expect(await res.json()).toEqual({ error: "could not be checked", code: "sheets_unreadable", errors: [], repairs: {} });
  });

  it("adds no sheets key to any other refusal", async () => {
    backendReturns({ detail: { code: "direction_changed", message: "changed", errors: [], repairs: {} } }, 409);
    const body = await (await POST(post())).json();
    expect(body).toEqual({ error: "changed", code: "direction_changed", errors: [], repairs: {} });
    expect("sheets" in body).toBe(false);
  });

  it("stage 2F: passes on the Staging the page showed, and adds nothing without one", async () => {
    backendReturns({ approval: {} }, 200);
    await POST(post({ stagingDigest: "st" }));
    await POST(post());
    const sent = mockFetch.mock.calls.map(([, init]) => JSON.parse(init.body));
    expect(sent[0].staging_digest).toBe("st");
    expect("staging_digest" in sent[1]).toBe(false);
  });
});
