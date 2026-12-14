import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const gemini = vi.hoisted(() => ({ callGeminiText: vi.fn() }));
const glossary = vi.hoisted(() => ({ getIdConverter: vi.fn() }));
vi.mock("@/lib/ai/gemini", () => gemini);
vi.mock("@/components/Mithril/services/firestore/idConverter", () => glossary);

import { POST } from "./route";

const CAFE =
  "A downtown cafe in Da Nang decorated with ivy, where a lot of Korean is heard. The place where Suah drank condensed milk coffee, talked on the phone with 민희, and observed 최윤재 for the first time.";
const CLEAN = {
  en: "A downtown cafe decorated with ivy, outdoor tables, empty chairs, deserted.",
  ko: "담쟁이로 장식된 시내 카페, 야외 테이블, 빈 의자, 인적 없음.",
};

const reply = (text: string) => ({ candidates: [{ content: { parts: [{ text }] } }] });
const call = async (body: unknown) => {
  const res = await POST(new NextRequest("http://localhost/api/rc3-background-set", { method: "POST", body: JSON.stringify(body) }));
  return { status: res.status, data: await res.json() };
};

beforeEach(() => {
  vi.stubEnv("GEMINI_API_KEY", "k");
  gemini.callGeminiText.mockReset();
  glossary.getIdConverter.mockReset();
  glossary.getIdConverter.mockResolvedValue({
    glossary: [{ name: "Suah", type: "CHARACTER", variants: [{ id: "C_SUAH" }] }, { name: "민희", type: "CHARACTER", variants: [] }],
  });
  gemini.callGeminiText.mockResolvedValue(reply(JSON.stringify(CLEAN)));
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});

describe("/api/rc3-background-set", () => {
  it("R3: gives {en, ko, mode: set} for a clean set, reading the glossary once", async () => {
    const out = await call({ projectId: "p1", description: CAFE });
    expect(out).toEqual({ status: 200, data: { ...CLEAN, mode: "set", promptVersion: "1.0.0" } });
    expect(glossary.getIdConverter).toHaveBeenCalledTimes(1);
    const params = gemini.callGeminiText.mock.calls[0][0].params;
    expect(params.contents[0].parts[0].text).toContain(CAFE);
    expect(params.config.responseMimeType).toBe("application/json");
    expect(gemini.callGeminiText.mock.calls[0][0].meta).toMatchObject({ stage: "rc3_background_set", projectId: "p1" });
  });

  it("treats a project with no glossary doc as no names", async () => {
    glossary.getIdConverter.mockResolvedValue(null);
    expect((await call({ projectId: "p1", description: CAFE })).data.mode).toBe("set");
  });

  it("R4: falls back when the output names a character, with 200", async () => {
    gemini.callGeminiText.mockResolvedValue(reply(JSON.stringify({ ...CLEAN, en: "Suah's cafe table, deserted" })));
    expect(await call({ projectId: "p1", description: CAFE })).toEqual({ status: 200, data: { fallback: "character_name" } });
  });

  it("falls back on a person word", async () => {
    gemini.callGeminiText.mockResolvedValue(reply(JSON.stringify({ ...CLEAN, en: "a man waits by the bar" })));
    expect((await call({ projectId: "p1", description: CAFE })).data).toEqual({ fallback: "person_word" });
  });

  it("R5: no glossary, no model call", async () => {
    glossary.getIdConverter.mockRejectedValue(new Error("down"));
    expect((await call({ projectId: "p1", description: CAFE })).data).toEqual({ fallback: "glossary_unavailable" });
    expect(gemini.callGeminiText).not.toHaveBeenCalled();
  });

  it("R5: no API key, provider error, empty output, bad JSON, wrong types", async () => {
    vi.stubEnv("GEMINI_API_KEY", "");
    expect((await call({ projectId: "p1", description: CAFE })).data).toEqual({ fallback: "no_api_key" });
    vi.stubEnv("GEMINI_API_KEY", "k");
    gemini.callGeminiText.mockRejectedValueOnce(new Error("boom"));
    expect((await call({ projectId: "p1", description: CAFE })).data).toEqual({ fallback: "provider_error" });
    gemini.callGeminiText.mockResolvedValueOnce(reply("  "));
    expect((await call({ projectId: "p1", description: CAFE })).data).toEqual({ fallback: "safety_blocked" });
    gemini.callGeminiText.mockResolvedValueOnce(reply("not json"));
    expect((await call({ projectId: "p1", description: CAFE })).data).toEqual({ fallback: "invalid" });
    gemini.callGeminiText.mockResolvedValueOnce(reply(JSON.stringify({ en: 1, ko: 2 })));
    expect((await call({ projectId: "p1", description: CAFE })).data).toEqual({ fallback: "invalid" });
  });

  it("rejects a body without projectId or description with 400", async () => {
    for (const body of [{}, { projectId: "p1" }, { projectId: "p1", description: " " }, { projectId: 1, description: "x" }]) {
      expect(await call(body)).toEqual({ status: 400, data: { error: "Missing or invalid projectId/description" } });
    }
    expect(gemini.callGeminiText).not.toHaveBeenCalled();
  });
});
