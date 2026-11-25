import type { TranslationKey } from "@/lib/i18n";

/**
 * The staging view's check lists in plain words (owner decisions CL-1 to CL-8, 2026-11-18;
 * docs/audit/rc4/E1/continuity_list_review/). Every rule code the backend writes into a check list belongs to one
 * family, and the owner reads the family's sentence; the code itself only shows under "Technical details". A code this
 * map does not know falls to "other", so a new rule never shows bare. Where a code is also in the admin tab's groups
 * (`continuityRules.ts`, E4c), it sits in the same family.
 */
export type CheckFamily =
  | "position"
  | "reblock"
  | "side"
  | "door"
  | "places"
  | "objects"
  | "clothing"
  | "condition"
  | "change"
  | "ability"
  | "camera"
  | "opening"
  | "acting"
  | "address"
  | "series"
  | "flashback"
  | "repair"
  | "unchecked"
  | "note"
  | "other";

/** The codes of each family: the v1 checker's, the v4 engine's, calibration's and the direction-level checks'. */
export const FAMILY_CODES: Record<Exclude<CheckFamily, "other">, readonly string[]> = {
  position: [
    "ENTRY_DEPARTURE",
    "CT01",
    "CT02",
    "CT03",
    "CT05",
    "CT07",
    "CT24",
    "NOT_PRESENT",
    "ACTOR_ABSENT",
    "ENTER_WHILE_PRESENT",
    "NOT_REACHABLE",
    "CONTACT_NOT_ADJACENT",
  ],
  reblock: [
    "REBLOCK_WITHOUT_REASON",
    "REBLOCK_NOT_AT_CUT",
    "REBLOCK_NO_SETUP_CHANGE",
    "REBLOCK_UNSOURCED",
    "REBLOCK_REASON_NOT_ALLOWED",
    "REBLOCK_OUT_OF_SCOPE",
    "CT23",
  ],
  side: ["SIDE_CHANGE", "SIDE_CHANGE_WITHOUT_CROSSING", "REBLOCK_CROSSES_SIDE", "CT15"],
  door: [
    "DOOR_PASSAGE_CLOSED",
    "CT04",
    "ALREADY_OPEN",
    "ALREADY_CLOSED",
    "DOOR_BLOCKED",
    "BLOCK_CLOSED_DOOR",
    "NOT_BLOCKING",
    "BOUNDARY_WITHOUT_DOOR",
  ],
  places: ["ZONE_UNMAPPED", "OPENING_UNMAPPED", "UNKNOWN_ZONE", "UNKNOWN_OPENING", "OPENING_NOT_ADJACENT", "CT06", "CT17", "CT18"],
  objects: [
    "NEW_PROP_IN_CONTINUOUS_ENTRY",
    "PROP_ID_REPLACED",
    "NOT_HOLDING",
    "HELD_BY_OTHER",
    "HOLDER_CONFLICT",
    "CARRY_INVALID",
    "CONTAINER_CYCLE",
    "CT10",
    "CT14",
    "CT25",
    "ITEM_DESTROYED",
  ],
  clothing: ["OUTFIT_WITHOUT_SOURCE", "OUTFIT_CHANGE_WITHOUT_SKIP"],
  condition: [
    "CONDITION_WITHOUT_SOURCE",
    "CONDITION_KIND_INVALID",
    "CONDITION_KIND_MISSING",
    "PHYSICAL_WITHOUT_EVIDENCE",
    "PERMANENT_WITHOUT_EVIDENCE",
    "HEAL_WITHOUT_INJURY",
    "HEAL_TARGET_AMBIGUOUS",
    "ACTS_AGAINST_CONDITION",
    "SCRIPT_SEES_WHILE_BLIND",
    "ENTRY_CONTRADICTS_STATE",
  ],
  change: ["WORLD_CHANGE_WITHOUT_SOURCE", "CHANGE_WITHOUT_SOURCE", "CT12", "CT13"],
  ability: ["ABILITY_WITHOUT_ID", "IDENTITY_WITHOUT_ID", "ABILITY_UNAVAILABLE", "ABILITY_UNKNOWN"],
  camera: ["SIDES_SWAPPED", "CONTINUOUS_SETUP_CHANGED", "CT16"],
  opening: ["SCENE_OPENS_CONTINUOUS", "CT22"],
  acting: ["EMOTION_JUMP", "MISSING_REACTION", "NO_PERFORMANCE", "NO_SHEET", "NUANCE_PATH", "EXPRESSION_AGAINST_LINE"],
  address: ["WRONG_ADDRESS"],
  series: ["LEDGER_POSSESSION", "LEDGER_CONDITION"],
  flashback: ["FLASHBACK_UNANCHORED", "FLASHBACK_PRESENT_VARIANT"],
  repair: ["REPAIR_UNSUPPORTED_CHANGE"],
  unchecked: ["ENGINE_ERROR", "ROOM_UNAVAILABLE", "UNKNOWN_ENTITY", "UNKNOWN_VERB", "SHOTS_MISMATCH"],
  note: ["DESCRIPTION_KEPT", "STATE_DEMOTED"],
};

const FAMILY_OF: ReadonlyMap<string, CheckFamily> = new Map(
  (Object.entries(FAMILY_CODES) as [CheckFamily, readonly string[]][]).flatMap(([family, codes]) =>
    codes.map((code) => [code, family] as const)
  )
);

/** The family a rule code belongs to; any code this map does not know is "other". */
export function checkFamily(code: string | null | undefined): CheckFamily {
  return (code && FAMILY_OF.get(code)) || "other";
}

const FAMILY_KEYS: Record<CheckFamily, TranslationKey> = {
  position: "rc3_check_family_position",
  reblock: "rc3_check_family_reblock",
  side: "rc3_check_family_side",
  door: "rc3_check_family_door",
  places: "rc3_check_family_places",
  objects: "rc3_check_family_objects",
  clothing: "rc3_check_family_clothing",
  condition: "rc3_check_family_condition",
  change: "rc3_check_family_change",
  ability: "rc3_check_family_ability",
  camera: "rc3_check_family_camera",
  opening: "rc3_check_family_opening",
  acting: "rc3_check_family_acting",
  address: "rc3_check_family_address",
  series: "rc3_check_family_series",
  flashback: "rc3_check_family_flashback",
  repair: "rc3_check_family_repair",
  unchecked: "rc3_check_family_unchecked",
  note: "rc3_check_family_note",
  other: "rc3_check_family_other",
};

/** The family's sentence. */
export function familyKey(family: CheckFamily): TranslationKey {
  return FAMILY_KEYS[family];
}

/** CL-7: a short word beside the colour, so colour is not the only sign of how serious a line is. */
export function severityKey(level: string | null | undefined): TranslationKey {
  return level === "error" ? "rc3_check_severity_error" : "rc3_check_severity_warning";
}

/**
 * A shot as people say it: `SH005`, `S02_SH005`, `S02_SHOT5` or `S01_05` becomes `5`. Anything else is `null`, and the
 * line leaves it out: a raw ID never shows in the main line (CL-4).
 */
export function shotNumber(shotId: string | null | undefined): string | null {
  if (!shotId) return null;
  const match = /(?:^|_)SH(?:OT)?0*(\d+)$/i.exec(shotId) ?? /^S\d+_0*(\d+)$/i.exec(shotId);
  return match ? match[1] : null;
}
