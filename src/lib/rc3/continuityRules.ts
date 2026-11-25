/**
 * RC4 E4c (owner decisions U-E4c-1 to U-E4c-7, 2026-11-18): the admin's read-only "Continuity rules" tab. The types of
 * `GET /api/rc3-approvals/continuity-rules`, a pure view model in plain language (rule codes only under "Details"),
 * and the one call. Nothing here writes: the calibration script stays the only writer.
 */
import type { TranslationKey } from "@/lib/i18n";

export type ContinuityStage = "S1" | "S2";

export interface ContinuityAggregate {
  labelled: number;
  falseAlarms: number;
  rate: number | null;
  readyFor: ContinuityStage | null;
  sources: Record<string, number>;
  countFrom: string | null;
}

export interface ContinuityRule {
  ruleId: string;
  stage: ContinuityStage;
  since: string | null;
  reason: string | null;
  countFrom: string | null;
  aggregate: ContinuityAggregate | null;
}

export interface ContinuityHistoryEntry {
  revision: number | null;
  at: string | null;
  command: string | null;
  by: { uid: string | null };
  changes: { rule: string | null; from: string | null; to: string | null }[];
}

export interface ContinuityRulesResponse {
  record: { status: "missing" | "ok" | "invalid"; revision: number | null; updatedAt: string | null };
  threshold: { rate: number; strictlyAbove: boolean; minLabels: number };
  rules: ContinuityRule[];
  alwaysGating: string[];
  lastChange: string | null;
  history: ContinuityHistoryEntry[];
}

/** A readable name for each rule that can become a warning (the backend's `DEMOTABLE`, 18 rules). */
export const RULE_NAME_KEYS: Record<string, TranslationKey> = {
  ENTRY_DEPARTURE: "rc3_continuity_rules_rule_entry_departure",
  CT07: "rc3_continuity_rules_rule_ct07",
  CT23: "rc3_continuity_rules_rule_ct23",
  CT25: "rc3_continuity_rules_rule_ct25",
  NEW_PROP_IN_CONTINUOUS_ENTRY: "rc3_continuity_rules_rule_new_prop",
  PROP_ID_REPLACED: "rc3_continuity_rules_rule_prop_replaced",
  CHANGE_WITHOUT_SOURCE: "rc3_continuity_rules_rule_change_without_source",
  OUTFIT_WITHOUT_SOURCE: "rc3_continuity_rules_rule_outfit_without_source",
  WORLD_CHANGE_WITHOUT_SOURCE: "rc3_continuity_rules_rule_world_without_source",
  ABILITY_WITHOUT_ID: "rc3_continuity_rules_rule_ability_without_id",
  IDENTITY_WITHOUT_ID: "rc3_continuity_rules_rule_identity_without_id",
  REBLOCK_WITHOUT_REASON: "rc3_continuity_rules_rule_reblock_without_reason",
  REBLOCK_NOT_AT_CUT: "rc3_continuity_rules_rule_reblock_not_at_cut",
  REBLOCK_NO_SETUP_CHANGE: "rc3_continuity_rules_rule_reblock_no_setup_change",
  REBLOCK_UNSOURCED: "rc3_continuity_rules_rule_reblock_unsourced",
  REBLOCK_REASON_NOT_ALLOWED: "rc3_continuity_rules_rule_reblock_reason_not_allowed",
  REBLOCK_OUT_OF_SCOPE: "rc3_continuity_rules_rule_reblock_out_of_scope",
  REPAIR_UNSUPPORTED_CHANGE: "rc3_continuity_rules_rule_repair_unsupported",
};

/** The rules that always need an answer, grouped by why (anything unknown falls into "other"). */
const GROUPS: { key: TranslationKey; rules: string[] }[] = [
  { key: "rc3_continuity_rules_group_side", rules: ["SIDE_CHANGE", "REBLOCK_CROSSES_SIDE", "SIDE_CHANGE_WITHOUT_CROSSING"] },
  {
    key: "rc3_continuity_rules_group_places",
    rules: ["ZONE_UNMAPPED", "OPENING_UNMAPPED", "UNKNOWN_ZONE", "UNKNOWN_OPENING", "OPENING_NOT_ADJACENT"],
  },
  { key: "rc3_continuity_rules_group_system", rules: ["ENGINE_ERROR", "ROOM_UNAVAILABLE", "UNKNOWN_ENTITY", "UNKNOWN_VERB"] },
  {
    key: "rc3_continuity_rules_group_conditions",
    rules: [
      "PHYSICAL_WITHOUT_EVIDENCE",
      "PERMANENT_WITHOUT_EVIDENCE",
      "CONDITION_KIND_MISSING",
      "HEAL_WITHOUT_INJURY",
      "HEAL_TARGET_AMBIGUOUS",
    ],
  },
  {
    key: "rc3_continuity_rules_group_impossible",
    rules: [
      "DOOR_PASSAGE_CLOSED",
      "NOT_REACHABLE",
      "NOT_HOLDING",
      "HELD_BY_OTHER",
      "ALREADY_OPEN",
      "ALREADY_CLOSED",
      "DOOR_BLOCKED",
      "BLOCK_CLOSED_DOOR",
      "NOT_BLOCKING",
      "CONTAINER_CYCLE",
      "CONTACT_NOT_ADJACENT",
      "ACTOR_ABSENT",
      "ENTER_WHILE_PRESENT",
      "HOLDER_CONFLICT",
      "CARRY_INVALID",
    ],
  },
];
const OTHER_GROUP: TranslationKey = "rc3_continuity_rules_group_other";

export interface ContinuityRuleView {
  ruleId: string;
  nameKey: TranslationKey | null;
  stage: ContinuityStage;
  answers: number;
  sharePercent: number | null;
  ready: boolean;
  countFrom: string | null;
  since: string | null;
  reason: string | null;
}

export interface ContinuityRulesView {
  summary: "missing" | "invalid" | "all_answer" | "some_warnings";
  warnings: number;
  calibrated: boolean;
  minLabels: number;
  thresholdPercent: number;
  rules: ContinuityRuleView[];
  groups: { key: TranslationKey; rules: string[] }[];
  history: { at: string | null; kind: "warning" | "answer" | "other"; rules: string[] }[];
  lastChange: string | null;
}

/** The view the tab renders: warnings first, then by readable order of the backend's list. */
export function continuityRulesView(data: ContinuityRulesResponse): ContinuityRulesView {
  const rules: ContinuityRuleView[] = data.rules.map((rule) => {
    const aggregate = rule.aggregate;
    const answers = aggregate?.labelled ?? 0;
    return {
      ruleId: rule.ruleId,
      nameKey: RULE_NAME_KEYS[rule.ruleId] ?? null,
      stage: rule.stage,
      answers,
      sharePercent: answers > 0 && aggregate?.rate != null ? Math.round(aggregate.rate * 100) : null,
      ready: rule.stage === "S2" && aggregate?.readyFor === "S1",
      countFrom: rule.countFrom,
      since: rule.since,
      reason: rule.reason,
    };
  });
  rules.sort((a, b) => (a.stage === b.stage ? 0 : a.stage === "S1" ? -1 : 1));
  const warnings = rules.filter((r) => r.stage === "S1").length;
  const known = new Set(GROUPS.flatMap((g) => g.rules));
  const always = new Set(data.alwaysGating);
  const groups = GROUPS.map((g) => ({ key: g.key, rules: g.rules.filter((r) => always.has(r)) })).filter(
    (g) => g.rules.length > 0
  );
  const other = data.alwaysGating.filter((r) => !known.has(r));
  if (other.length) groups.push({ key: OTHER_GROUP, rules: other });
  const summary =
    data.record.status === "missing"
      ? "missing"
      : data.record.status === "invalid"
        ? "invalid"
        : warnings > 0
          ? "some_warnings"
          : "all_answer";
  return {
    summary,
    warnings,
    calibrated: data.rules.some((r) => r.aggregate != null),
    minLabels: data.threshold.minLabels,
    thresholdPercent: Math.round(data.threshold.rate * 100),
    rules,
    groups,
    history: data.history.map((entry) => ({
      at: entry.at,
      kind: entry.command === "rebuild" ? "warning" : entry.command === "return-to-s2" ? "answer" : "other",
      rules: entry.changes.map((c) => c.rule).filter((r): r is string => typeof r === "string"),
    })),
    lastChange: data.lastChange,
  };
}

export class ContinuityRulesError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code?: string
  ) {
    super(message);
  }
}

/** The one call. `not_found` (the v4 path is off here) is an error the tab hides itself on. */
export async function fetchContinuityRules(): Promise<ContinuityRulesResponse> {
  const response = await fetch("/api/rc3-approvals/continuity-rules", { method: "GET" });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new ContinuityRulesError(data?.error || "Failed to load", response.status, data?.code);
  }
  return data as ContinuityRulesResponse;
}

/** A date as the page shows it (the day only; the backend's times carry an offset). */
export function dayOf(at: string | null): string {
  return at ? at.slice(0, 10) : "";
}
