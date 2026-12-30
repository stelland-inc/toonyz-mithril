import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const mockFetch = vi.fn();
const mockStyle = vi.hoisted(() => vi.fn());

vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: async () => ({ userId: "u1", email: "a@b.c" }) }));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({}) }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));
vi.mock("@/components/Mithril/services/firestore/propDesigner", () => ({ getStyleProfile: mockStyle }));

import { POST } from "./route";

const BODY = { projectId: "p1", propId: "prop1", propName: "Mina", category: "character", prompt: "SHEET PROMPT" };
const EDIT = { url: "https://bucket.s3.amazonaws.com/a.png", before: "a black coat", after: "a white hanbok" };

const post = (body: object) =>
  POST(new NextRequest("http://localhost/api/prop-design/orchestrator/submit", { method: "POST", body: JSON.stringify(body) }));
const sent = () => mockFetch.mock.calls[0][1].body as string;

beforeEach(() => {
  mockFetch.mockReset();
  mockStyle.mockResolvedValue(null);
  mockFetch.mockResolvedValue({ ok: true, status: 200, text: async () => JSON.stringify({ job_id: "j1" }) });
  vi.stubGlobal("fetch", mockFetch);
  vi.spyOn(crypto, "randomUUID").mockReturnValue("00000000-0000-0000-0000-000000000000");
});

describe("prop design submit proxy (#1071)", () => {
  it("without the new fields the body sent on is as before", async () => {
    expect((await post(BODY)).status).toBe(200);
    expect(sent()).toBe(
      JSON.stringify({
        project_id: "p1", prop_id: "prop1", prop_name: "Mina", category: "character", prompt: "SHEET PROMPT",
        reference_urls: [], run_id: "00000000-0000-0000-0000-000000000000", style_anchor_urls: [],
        identity_anchor_urls: [], style_rules: "", max_style_retries: 2, aspect_ratio: "1:1",
      })
    );
  });

  it("forwards the edit and the style in snake case", async () => {
    expect((await post({ ...BODY, editBase: EDIT, styleText: "cartoon" })).status).toBe(200);
    expect(JSON.parse(sent())).toMatchObject({
      prompt: "SHEET PROMPT", edit_base_url: EDIT.url, edit_before: EDIT.before, edit_after: EDIT.after,
      style_text: "cartoon",
    });
  });

  it.each([
    ["not https", { ...EDIT, url: "http://bucket.s3.amazonaws.com/a.png" }],
    ["not a URL", { ...EDIT, url: "a.png" }],
    ["no text before", { ...EDIT, before: " " }],
    ["no text after", { url: EDIT.url, before: EDIT.before }],
    ["not an object", null],
  ])("a bad editBase (%s) is a 400 that never reaches the backend", async (_name, editBase) => {
    expect((await post({ ...BODY, editBase })).status).toBe(400);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("sends no style images with a sheet drawn from comic panels (#1209), and sends them otherwise", async () => {
    mockStyle.mockResolvedValue({ anchors: ["https://s3/style.png"], styleRules: "" });
    const panels = { ...BODY, identityAnchorImages: ["https://s3/panel.jpg"] };
    await post({ ...panels, fromPanels: true });
    expect(JSON.parse(sent())).toMatchObject({
      from_panels: true, style_anchor_urls: [], reference_urls: ["https://s3/panel.jpg"], identity_anchor_urls: ["https://s3/panel.jpg"],
    });
    mockFetch.mockClear();
    await post(panels);
    expect(JSON.parse(sent()).style_anchor_urls).toEqual(["https://s3/style.png"]);
    expect(JSON.parse(sent())).not.toHaveProperty("from_panels");
  });

  it("marks the text-to-video flow's sheets for OpenAI (12-17), and only those", async () => {
    const flowPost = (headers: Record<string, string>) =>
      POST(new NextRequest("http://localhost/api/prop-design/orchestrator/submit",
        { method: "POST", body: JSON.stringify(BODY), headers }));
    expect((await flowPost({ "X-Mithril-Flow": "text_to_video" })).status).toBe(200);
    expect(JSON.parse(sent()).draw_flow).toBe("text_to_video");
    mockFetch.mockClear();
    expect((await flowPost({ "X-Mithril-Flow": "manga" })).status).toBe(200);
    expect(JSON.parse(sent())).not.toHaveProperty("draw_flow");
  });
});
