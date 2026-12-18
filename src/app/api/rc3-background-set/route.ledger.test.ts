// 12-17 (real-output proof): the place-set call is booked on the project with the model that answered, before any
// check of its reply; the place picture's booking carries the project too.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const text = vi.hoisted(() => ({ callText: vi.fn(), textApiKey: vi.fn(() => "k") }));
const credit = vi.hoisted(() => ({ recordTextCredit: vi.fn(), recordImageCredit: vi.fn() }));
const glossary = vi.hoisted(() => ({ getIdConverter: vi.fn() }));
vi.mock("@/lib/ai/textRouter", () => text);
vi.mock("@/lib/ai/recordCredit", () => credit);
vi.mock("@/components/Mithril/services/firestore/idConverter", () => glossary);

import { POST } from "./route";

const usage = { input_tokens: 420, output_tokens: 75, provider: "openai", model: "gpt-6.2-sol" };
const answer = (body: string) => ({
  response: { candidates: [{ content: { parts: [{ text: body }] } }], usageMetadata: undefined },
  route: { provider: "openai", model: "gpt-6.2-sol" },
  usage,
  attempts: [{ attempt: 1, provider: "openai", model: "gpt-6.2-sol", status: "completed", usage }],
});
const call = (body: unknown) =>
  POST(new NextRequest("http://localhost/api/rc3-background-set", { method: "POST", body: JSON.stringify(body) }));

beforeEach(() => {
  text.callText.mockReset();
  credit.recordTextCredit.mockReset();
  glossary.getIdConverter.mockResolvedValue({ glossary: [] });
  vi.spyOn(console, "warn").mockImplementation(() => {});
});

describe("rc3-background-set booking", () => {
  it("books the call on the project with the routed provider, model and usage", async () => {
    text.callText.mockResolvedValue(answer(JSON.stringify({ en: "An empty invented room.", ko: "빈 방." })));
    const res = await call({ projectId: "p-invented", description: "An invented room." });
    expect(res.status).toBe(200);
    expect(credit.recordTextCredit).toHaveBeenCalledTimes(1);
    expect(credit.recordTextCredit.mock.calls[0][0]).toMatchObject({
      providerId: "openai", model: "gpt-6.2-sol", usage, jobType: "rc3_background_set", projectId: "p-invented",
    });
  });

  it("books a paid call even when its reply is not used", async () => {
    text.callText.mockResolvedValue(answer("not json"));
    const res = await call({ projectId: "p-invented", description: "An invented room." });
    expect((await res.json()).fallback).toBe("invalid");
    expect(credit.recordTextCredit).toHaveBeenCalledTimes(1);
  });
});
