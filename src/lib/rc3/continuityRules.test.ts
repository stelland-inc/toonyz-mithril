import { describe, expect, it } from "vitest";
import { translate } from "@/lib/i18n";
import {
  continuityRulesView,
  dayOf,
  RULE_NAME_KEYS,
  type ContinuityRule,
  type ContinuityRulesResponse,
} from "./continuityRules";

const DEMOTABLE = Object.keys(RULE_NAME_KEYS);
const AT = "2026-11-18T05:00:00+00:00";

function rule(ruleId: string, over: Partial<ContinuityRule> = {}): ContinuityRule {
  return { ruleId, stage: "S2", since: null, reason: null, countFrom: null, aggregate: null, ...over };
}

function data(over: Partial<ContinuityRulesResponse> = {}): ContinuityRulesResponse {
  return {
    record: { status: "missing", revision: null, updatedAt: null },
    threshold: { rate: 0.2, strictlyAbove: true, minLabels: 20 },
    rules: DEMOTABLE.map((id) => rule(id)),
    alwaysGating: ["NOT_REACHABLE", "SIDE_CHANGE", "ZONE_UNMAPPED", "ENGINE_ERROR", "PHYSICAL_WITHOUT_EVIDENCE", "NEW_RULE_X"],
    lastChange: null,
    history: [],
    ...over,
  };
}

describe("RC4 E4c continuity rules view", () => {
  it("names all 18 demotable rules, in KO and EN", () => {
    expect(DEMOTABLE).toHaveLength(18);
    for (const key of Object.values(RULE_NAME_KEYS)) {
      expect(translate(key, "ko")).not.toBe(key);
      expect(translate(key, "en")).not.toBe(key);
    }
  });

  it("with no record: every check needs an answer, nothing calibrated", () => {
    const view = continuityRulesView(data());
    expect(view.summary).toBe("missing");
    expect(view.warnings).toBe(0);
    expect(view.calibrated).toBe(false);
    expect(view.rules.every((r) => r.stage === "S2" && r.answers === 0 && r.sharePercent === null && !r.ready)).toBe(true);
    expect(view.thresholdPercent).toBe(20);
    expect(view.minLabels).toBe(20);
  });

  it("an invalid record says so", () => {
    expect(continuityRulesView(data({ record: { status: "invalid", revision: 3, updatedAt: null } })).summary).toBe(
      "invalid"
    );
  });

  it("a valid record: warnings first, answers, share and readiness from the stored aggregate", () => {
    const rules = DEMOTABLE.map((id) => rule(id));
    rules[0] = rule(DEMOTABLE[0], {
      aggregate: { labelled: 22, falseAlarms: 5, rate: 5 / 22, readyFor: "S1", sources: {}, countFrom: null },
    });
    rules[5] = rule(DEMOTABLE[5], { stage: "S1", since: AT, reason: "OD-3" });
    rules[6] = rule(DEMOTABLE[6], { countFrom: AT });
    const view = continuityRulesView(data({ record: { status: "ok", revision: 2, updatedAt: AT }, rules }));
    expect(view.summary).toBe("some_warnings");
    expect(view.warnings).toBe(1);
    expect(view.rules[0].ruleId).toBe(DEMOTABLE[5]);
    const first = view.rules.find((r) => r.ruleId === DEMOTABLE[0])!;
    expect([first.answers, first.sharePercent, first.ready]).toEqual([22, 23, true]);
    expect(view.rules.find((r) => r.ruleId === DEMOTABLE[6])!.countFrom).toBe(AT);
    expect(view.calibrated).toBe(true);
  });

  it("a rule already at S1 is never 'ready'; zero answers show no share", () => {
    const rules = [
      rule("CT25", {
        stage: "S1",
        aggregate: { labelled: 30, falseAlarms: 9, rate: 0.3, readyFor: "S1", sources: {}, countFrom: null },
      }),
      rule("CT07", { aggregate: { labelled: 0, falseAlarms: 0, rate: null, readyFor: null, sources: {}, countFrom: null } }),
    ];
    const view = continuityRulesView(data({ record: { status: "ok", revision: 1, updatedAt: AT }, rules }));
    expect(view.rules[0].ready).toBe(false);
    expect(view.rules[1].sharePercent).toBeNull();
  });

  it("an all-S2 valid record reads 'all need an answer'", () => {
    expect(continuityRulesView(data({ record: { status: "ok", revision: 1, updatedAt: AT } })).summary).toBe("all_answer");
  });

  it("groups the always-gating rules, an unknown one under 'other'", () => {
    const view = continuityRulesView(data());
    const keys = view.groups.map((g) => g.key);
    expect(keys).toEqual([
      "rc3_continuity_rules_group_side",
      "rc3_continuity_rules_group_places",
      "rc3_continuity_rules_group_system",
      "rc3_continuity_rules_group_conditions",
      "rc3_continuity_rules_group_impossible",
      "rc3_continuity_rules_group_other",
    ]);
    expect(view.groups.at(-1)!.rules).toEqual(["NEW_RULE_X"]);
    expect(view.groups.flatMap((g) => g.rules).sort()).toEqual([...data().alwaysGating].sort());
  });

  it("reads the history's commands as kinds", () => {
    const view = continuityRulesView(
      data({
        history: [
          { revision: 2, at: AT, command: "return-to-s2", by: { uid: "o" }, changes: [{ rule: "CT07", from: "S1", to: "S2" }] },
          { revision: 1, at: AT, command: "rebuild", by: { uid: "o" }, changes: [{ rule: "CT25", from: "S2", to: "S1" }] },
          { revision: 0, at: null, command: "other", by: { uid: null }, changes: [{ rule: null, from: null, to: null }] },
        ],
      })
    );
    expect(view.history.map((h) => [h.kind, h.rules])).toEqual([
      ["answer", ["CT07"]],
      ["warning", ["CT25"]],
      ["other", []],
    ]);
  });

  it("shows a day only", () => {
    expect(dayOf(AT)).toBe("2026-11-18");
    expect(dayOf(null)).toBe("");
  });
});
