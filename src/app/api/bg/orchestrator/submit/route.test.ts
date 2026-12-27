import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const mockFetch = vi.fn();

vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: async () => ({ userId: "u1", email: "a@b.c" }) }));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({}) }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

import { POST } from "./route";

const BODY = { projectId: "p1", bgId: "L1", bgAngle: "medium", bgName: "Kitchen", prompt: "A kitchen", aspectRatio: "16:9" };
const RC3 = {
  ...BODY,
  source: "rc3",
  task: "location_image",
  negatives: "text, watermark",
  connectedPlaces: ["Garden"],
  home: { url: "https://b.s3.amazonaws.com/h.png", name: "Maple House", relation: "home" },
};

const post = (body: object) =>
  POST(new NextRequest("http://localhost/api/bg/orchestrator/submit", { method: "POST", body: JSON.stringify(body) }));
const sent = () => JSON.parse(mockFetch.mock.calls[0][1].body as string);
const backend = (status: number, body: object) =>
  mockFetch.mockResolvedValue({ ok: status < 400, status, text: async () => JSON.stringify(body) });

beforeEach(() => {
  mockFetch.mockReset();
  backend(200, { job_id: "j1", status: "pending", created_at: "t" });
  vi.stubGlobal("fetch", mockFetch);
});

describe("bg submit proxy (#1161)", () => {
  it("without source the body sent on has none of the new fields", async () => {
    expect((await post({ ...BODY, task: "location_image", negatives: "x" })).status).toBe(200);
    const body = sent();
    for (const key of ["source", "task", "negatives", "connected_places", "home"]) expect(body).not.toHaveProperty(key);
  });

  it("passes the place drawing fields on in snake case", async () => {
    const res = await post(RC3);
    expect(res.status).toBe(200);
    expect(await res.json()).toMatchObject({ jobId: "j1" });
    expect(sent()).toMatchObject({
      source: "rc3",
      task: "location_image",
      negatives: "text, watermark",
      connected_places: ["Garden"],
      home: RC3.home,
    });
  });

  it.each([
    [400, { code: "person_in_prompt", message: "A person is in the prompt" }],
    [402, { code: "balance_too_low", message: "Balance too low", balanceUsd: 0.1, estimateUsd: 0.16 }],
    [403, { code: "forbidden", message: "You cannot draw for this project." }],
    [409, { code: "already_running", message: "Already drawing", jobId: "j0" }],
  ])("passes a %i refusal on with its code and message", async (status, detail) => {
    backend(status, { detail });
    const res = await post(RC3);
    expect(res.status).toBe(status);
    expect(await res.json()).toMatchObject({ error: detail.message, code: detail.code });
  });

  it("keeps a plain string error as it was", async () => {
    backend(500, { detail: "boom" });
    const res = await post(BODY);
    expect(res.status).toBe(500);
    expect(await res.json()).toEqual({ error: "boom" });
  });
});
