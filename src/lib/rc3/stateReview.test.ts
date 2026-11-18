import { afterEach, describe, expect, it, vi } from "vitest";
import { translate, type TranslationKey } from "@/lib/i18n";
import type { Rc3StateReviewItem } from "@/components/Mithril/services/firestore/types";
import {
  answerStateReview,
  helpKey,
  offeredAnswers,
  refusalKey,
  sceneReview,
  sentenceKey,
  sentenceValues,
  shotLabel,
  StateReviewRefused,
  supersedesFor,
  valueText,
} from "./stateReview";

const t = (key: TranslationKey) => translate(key, "en");
const NAMES: Record<string, string> = { C_HOST: "Mina", P_PHONE: "her phone", z_bed: "the bed" };
const name = (id: string | null | undefined) => (id ? NAMES[id] ?? id : "");

const ON = { enabled: true, accept: true, notAcceptable: ["NOT_REACHABLE"] };

function item(over: Partial<Rc3StateReviewItem> = {}): Rc3StateReviewItem {
  return {
    id: "i1",
    scene: "S02",
    kind: "event",
    entity: "C_HOST",
    attribute: "event",
    rules: ["SIDE_CHANGE"],
    inherited: null,
    staged: { verb: "cross", actor: "C_HOST", target: "P_PHONE" },
    shot: "SH005",
    answers: ["accept_staged", "keep_inherited", "restage"],
    answer: null,
    open: true,
    ...over,
  };
}

const owner = (answer: "keep_inherited" | "restage" | "accept_staged", stale = false) => ({
  answerId: "a1",
  answer,
  reason: "why",
  at: "2026-11-18T00:00:00Z",
  stale,
});

/** The engine's integrity rules (rc3_state_v2.INTEGRITY, 2026-11-18): each must read as a sentence. */
const INTEGRITY = [
  "ENTRY_DEPARTURE", "NEW_PROP_IN_CONTINUOUS_ENTRY", "PROP_ID_REPLACED", "ZONE_UNMAPPED", "OPENING_UNMAPPED",
  "UNKNOWN_ZONE", "UNKNOWN_OPENING", "UNKNOWN_ENTITY", "UNKNOWN_VERB", "DOOR_PASSAGE_CLOSED", "NOT_REACHABLE",
  "NOT_HOLDING", "HELD_BY_OTHER", "ALREADY_OPEN", "ALREADY_CLOSED", "DOOR_BLOCKED", "BLOCK_CLOSED_DOOR",
  "NOT_BLOCKING", "CONTAINER_CYCLE", "CONTACT_NOT_ADJACENT", "SIDE_CHANGE_WITHOUT_CROSSING", "ACTOR_ABSENT",
  "ENTER_WHILE_PRESENT", "HOLDER_CONFLICT", "CARRY_INVALID", "REBLOCK_WITHOUT_REASON", "REBLOCK_NOT_AT_CUT",
  "REBLOCK_NO_SETUP_CHANGE", "REBLOCK_UNSOURCED", "REBLOCK_REASON_NOT_ALLOWED", "REBLOCK_OUT_OF_SCOPE",
  "REBLOCK_CROSSES_SIDE", "CHANGE_WITHOUT_SOURCE", "SIDE_CHANGE", "OUTFIT_WITHOUT_SOURCE",
  "WORLD_CHANGE_WITHOUT_SOURCE", "ABILITY_WITHOUT_ID", "IDENTITY_WITHOUT_ID", "HEAL_WITHOUT_INJURY",
  "CONDITION_KIND_MISSING", "PERMANENT_WITHOUT_EVIDENCE", "PHYSICAL_WITHOUT_EVIDENCE", "ENGINE_ERROR",
  "ROOM_UNAVAILABLE", "REPAIR_UNSUPPORTED_CHANGE", "OPENING_NOT_ADJACENT", "HEAL_TARGET_AMBIGUOUS", "CT07", "CT23",
  "CT25",
];
/** Starting-state rules: worded by attribute on a departure item. */
const STARTING = new Set(["ENTRY_DEPARTURE", "CT07", "CT23", "CT25", "NEW_PROP_IN_CONTINUOUS_ENTRY", "PROP_ID_REPLACED"]);

describe("RC4 E4a: which answers are offered (U-E4-3)", () => {
  it("offers the engine's stored answers, in a fixed order", () => {
    expect(offeredAnswers(item(), ON)).toEqual(["keep_inherited", "accept_staged", "restage"]);
    expect(offeredAnswers(item({ answers: ["keep_inherited", "restage"] }), ON)).toEqual(["keep_inherited", "restage"]);
  });

  it("drops accepting when the server can't take it or the rule is never accepted", () => {
    expect(offeredAnswers(item(), { ...ON, accept: false })).toEqual(["keep_inherited", "restage"]);
    expect(offeredAnswers(item({ rules: ["NOT_REACHABLE"] }), ON)).toEqual(["keep_inherited", "restage"]);
  });

  it("offers nothing while review answers are off here, or for a scene that couldn't be checked (C-3)", () => {
    expect(offeredAnswers(item(), { ...ON, enabled: false })).toEqual([]);
    expect(offeredAnswers(item(), null)).toEqual([]);
    expect(offeredAnswers(item({ kind: "engine", rules: ["ENGINE_ERROR"] }), ON)).toEqual([]);
    expect(offeredAnswers(item({ rules: ["ROOM_UNAVAILABLE"] }), ON)).toEqual([]);
  });
});

describe("RC4 E4a: what a new answer supersedes (D-4)", () => {
  it("is nothing for a first answer, the owner's latest answer otherwise, and never a demotion", () => {
    expect(supersedesFor(item())).toBeNull();
    expect(supersedesFor(item({ answer: owner("keep_inherited") }))).toBe("a1");
    expect(supersedesFor(item({ answer: owner("accept_staged", true) }))).toBe("a1");
    expect(supersedesFor(item({ answer: owner("accept_staged"), demoted: { stage: "S1", rules: ["SIDE_CHANGE"], answerId: "a1" } }))).toBeNull();
  });
});

describe("RC4 E4a: a scene's items as listed", () => {
  it("splits open, waiting for a re-stage, answered and notes", () => {
    const parts = sceneReview({
      status: "review",
      reviewItems: [
        item({ id: "open" }),
        item({ id: "stale", answer: owner("keep_inherited", true) }),
        item({ id: "restage", answer: owner("restage") }),
        item({ id: "kept", answer: owner("keep_inherited"), open: false }),
        item({ id: "note", open: false, answer: owner("accept_staged"), demoted: { stage: "S1", rules: [], answerId: "a1" } }),
      ],
      findings: [{ rule: "REPAIR_UNSUPPORTED_CHANGE", level: "integrity" }],
    });
    expect(parts.open.map((i) => i.id)).toEqual(["open", "stale"]);
    expect(parts.restaging.map((i) => i.id)).toEqual(["restage"]);
    expect(parts.answered.map((i) => i.id)).toEqual(["kept"]);
    expect(parts.notes.map((i) => i.id)).toEqual(["note"]);
    expect(parts.unchecked).toBe(false);
    expect(parts.repairRefused).toBe(true);
  });

  it("marks a scene that couldn't be checked, and never asks for an answer there (C-3)", () => {
    const parts = sceneReview({ status: "review", reviewItems: [item({ id: "e", kind: "engine", rules: ["ENGINE_ERROR"] })] });
    expect(parts.unchecked).toBe(true);
    expect(parts.uncheckedItems.map((i) => i.id)).toEqual(["e"]);
    expect(parts.open).toEqual([]);
  });
});

describe("RC4 E4a: plain sentences (U-E4-5)", () => {
  it("gives every integrity rule its own sentence; only an unknown rule (or a refused repair, never an item) is generic", () => {
    for (const rule of INTEGRITY) {
      const it = STARTING.has(rule) ? item({ kind: "departure", attribute: "zone", rules: [rule] }) : item({ rules: [rule] });
      const key = sentenceKey(it);
      if (rule === "REPAIR_UNSUPPORTED_CHANGE") expect(key).toBe("rc3_state_review_generic");
      else expect(key, rule).not.toBe("rc3_state_review_generic");
      expect(t(key), rule).not.toMatch(/[A-Z]{3,}_[A-Z]/); // no rule code in the sentence
    }
    expect(sentenceKey(item({ rules: ["SOMETHING_NEW"] }))).toBe("rc3_state_review_generic");
  });

  it("words a starting-state change by its attribute, and a new object as such", () => {
    expect(sentenceKey(item({ kind: "departure", rules: ["ENTRY_DEPARTURE"] }))).toBe("rc3_state_review_departure");
    expect(sentenceKey(item({ kind: "prop", rules: ["NEW_PROP_IN_CONTINUOUS_ENTRY"] }))).toBe("rc3_state_review_new_object");
    const values = sentenceValues(
      item({ kind: "departure", attribute: "posture", inherited: "standing", staged: "lying", rules: ["CT07"] }),
      name,
      t
    );
    expect(values).toMatchObject({ who: "Mina", attr: "posture", before: "standing", now: "lying down" });
  });

  it("names the event's target and never shows an event as a value", () => {
    expect(sentenceValues(item({ rules: ["NOT_REACHABLE"] }), name, t)).toMatchObject({ who: "Mina", what: "her phone", shot: "SH005", now: "nothing" });
  });

  it("writes values in plain words: names, translated words, lists, never raw data", () => {
    expect(valueText(null, name, t)).toBe("nothing");
    expect(valueText("z_bed", name, t)).toBe("the bed");
    expect(valueText("ajar", name, t)).toBe("ajar");
    expect(valueText(["P_PHONE", "z_bed"], name, t)).toBe("her phone, the bed");
    expect(valueText([{ text: "a bruised arm", kind: "physical" }], name, t)).toBe("a bruised arm");
    expect(valueText({ position: "closed", blockedBy: null }, name, t)).toBe("closed");
    expect(valueText({ weird: { nested: true } }, name, t)).toBe("(see Details)");
  });
});

describe("RC4 E4a polish: shots as people say them, and what each choice does", () => {
  it("shows a shot by its number", () => {
    expect(shotLabel("S02_SH005")).toBe("5");
    expect(shotLabel("SH012")).toBe("12");
    expect(shotLabel("SH100")).toBe("100");
    expect(shotLabel("opening")).toBe("opening");
  });

  it("explains keep for an action and for the scene's start differently", () => {
    expect(helpKey("keep_inherited", item())).toBe("rc3_state_review_help_keep_event");
    expect(helpKey("keep_inherited", item({ kind: "departure" }))).toBe("rc3_state_review_help_keep_start");
    expect(helpKey("accept_staged", item())).toBe("rc3_state_review_help_accept");
    expect(helpKey("restage", item())).toBe("rc3_state_review_help_restage");
  });
});

describe("RC4 E4a: refusals in plain words", () => {
  it("maps each refusal to its message", () => {
    expect(refusalKey(new StateReviewRefused(403, "forbidden", ""))).toBe("rc3_state_review_refused_owner");
    expect(refusalKey(new StateReviewRefused(404, "not_found", ""))).toBe("rc3_state_review_refused_off");
    expect(refusalKey(new StateReviewRefused(422, "answer_not_supported", ""))).toBe("rc3_state_review_refused_accept");
    expect(refusalKey(new StateReviewRefused(409, "state_mismatch", ""))).toBe("rc3_state_review_refused_stale");
    expect(refusalKey(new StateReviewRefused(409, "answer_changed", ""))).toBe("rc3_state_review_refused_stale");
    expect(refusalKey(new StateReviewRefused(500, undefined, ""))).toBe("rc3_state_review_refused_other");
    expect(refusalKey(new Error("network"))).toBe("rc3_state_review_refused_other");
  });
});

describe("RC4 E4a: the answer call", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("posts the answer and returns the server's report, or throws the refusal", async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce({ ok: true, status: 200, json: async () => ({ changedScenes: ["S02"] }) });
    vi.stubGlobal("fetch", fetchMock);
    const body = { projectId: "p", runId: "r", directionId: "d", directionDigest: "g", sceneId: "S02", itemId: "i1",
      answer: "restage" as const, reason: "x", supersedes: null };
    expect(await answerStateReview(body)).toEqual({ changedScenes: ["S02"] });
    expect(fetchMock.mock.calls[0][0]).toBe("/api/rc3-approvals/direction/state-review");
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual(body);
    fetchMock.mockResolvedValueOnce({ ok: false, status: 409, json: async () => ({ code: "state_mismatch", error: "changed" }) });
    await expect(answerStateReview(body)).rejects.toMatchObject({ status: 409, code: "state_mismatch" });
  });
});
