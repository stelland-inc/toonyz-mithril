import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { translate, type TranslationKey } from "@/lib/i18n";
import { checkActions, everyErrorAllowsReason, reasonCanApprove, scriptRepairs, SCRIPT_REPAIRS } from "./scriptRepairs";
import type { ReviewLocation } from "./reviewItems";

describe("scriptRepairs (#1091)", () => {
  it("agrees with the backend's REPAIRS on edit, override and rerun for every Script code", () => {
    const source = fs.readFileSync(path.join(process.cwd(), "mithril-backend/app/core/rc3_workflow.py"), "utf8");
    const table = source.slice(source.indexOf("REPAIRS"), source.indexOf("MIN_REASON"));
    const part = table.slice(table.indexOf("# --- check_script ---"), table.indexOf("# --- check_direction ---"));
    const rows = [...part.matchAll(/"([A-Z_]+)":\s*\(([^)]*)\)/g)].map((m) => ({
      code: m[1],
      edit: /\bEDIT\b/.test(m[2]),
      override: /\bOVERRIDE\b/.test(m[2]),
      rerun: /\bRERUN\b/.test(m[2]),
    }));
    expect(rows.length).toBeGreaterThan(15);
    for (const { code, ...flags } of rows) expect([code, scriptRepairs(code)]).toEqual([code, flags]);
    // No frontend row the backend no longer has.
    expect(Object.keys(SCRIPT_REPAIRS).sort()).toEqual(rows.map((row) => row.code).sort());
  });

  it("reads SCHEMA:… as SCHEMA, and an unknown code as rerun only (as repairs_for)", () => {
    expect(scriptRepairs("SCHEMA:x")).toEqual(scriptRepairs("SCHEMA"));
    expect(scriptRepairs("SOMETHING_NEW")).toEqual({ edit: false, override: false, rerun: true });
  });

  it("a reason approves only when the contract is on and every error allows one (as _override)", () => {
    expect(reasonCanApprove(["UNKNOWN_LOCATION"], true)).toBe(true);
    expect(reasonCanApprove(["UNKNOWN_LOCATION", "UNKNOWN_ACTOR"], true)).toBe(true);
    expect(reasonCanApprove(["UNKNOWN_LOCATION", "DUPLICATE_SCENE"], true)).toBe(false);
    expect(reasonCanApprove(["UNKNOWN_LOCATION"], false)).toBe(false);
    expect(reasonCanApprove([], true)).toBe(false);
    expect(everyErrorAllowsReason(["UNKNOWN_LOCATION", "DUPLICATE_SCENE"])).toBe(false);
  });
});

describe("checkActions (#1091)", () => {
  const placed: ReviewLocation[] = [{ beatId: "S01_B01", scene: 1, line: null }];
  const item = (code: string, locations: ReviewLocation[] = [], severity: "blocking" | "warning" = "blocking") => ({ code, locations, severity });
  const ctx = (errors: string[], contract = true, canRunAgain = true) => ({
    reasonCanApprove: reasonCanApprove(errors, contract),
    everyErrorAllowsReason: everyErrorAllowsReason(errors),
    canRunAgain,
  });

  it.each([
    ["UNKNOWN_LOCATION alone, placed", item("UNKNOWN_LOCATION", placed), ctx(["UNKNOWN_LOCATION"]),
      { whyKey: "rc3_review_check_why_override", goToLine: false, approveWithReason: true, afterOthers: false, runAgain: true }],
    ["UNKNOWN_LOCATION alone, unplaced", item("UNKNOWN_LOCATION"), ctx(["UNKNOWN_LOCATION"]),
      { whyKey: "rc3_review_check_why_override", goToLine: false, approveWithReason: true, afterOthers: false, runAgain: true }],
    ["UNKNOWN_LOCATION beside DUPLICATE_SCENE", item("UNKNOWN_LOCATION", placed), ctx(["UNKNOWN_LOCATION", "DUPLICATE_SCENE"]),
      { whyKey: "rc3_review_check_why_override", goToLine: false, approveWithReason: false, afterOthers: true, runAgain: true }],
    ["DUPLICATE_SCENE alone", item("DUPLICATE_SCENE", placed), ctx(["DUPLICATE_SCENE"]),
      { whyKey: "rc3_review_check_why_rerun", goToLine: false, approveWithReason: false, afterOthers: false, runAgain: true }],
    ["DUPLICATE_ACTOR, placed", item("DUPLICATE_ACTOR", placed), ctx(["DUPLICATE_ACTOR"]),
      { whyKey: "rc3_review_check_why_blocking", goToLine: true, approveWithReason: false, afterOthers: false, runAgain: false }],
    ["DUPLICATE_ACTOR, unplaced", item("DUPLICATE_ACTOR"), ctx(["DUPLICATE_ACTOR"]),
      { whyKey: "rc3_review_check_why_blocking", goToLine: false, approveWithReason: false, afterOthers: false, runAgain: true }],
    ["UNKNOWN_LOCATION, contract off", item("UNKNOWN_LOCATION", placed, "warning"), ctx(["UNKNOWN_LOCATION"], false),
      { whyKey: "rc3_review_check_why_noedit_warning", goToLine: false, approveWithReason: false, afterOthers: false, runAgain: true }],
    ["UNKNOWN_ACTOR, contract off", item("UNKNOWN_ACTOR", placed, "warning"), ctx(["UNKNOWN_ACTOR"], false),
      { whyKey: "rc3_review_check_why_warning", goToLine: true, approveWithReason: false, afterOthers: false, runAgain: false }],
    ["an unknown code", item("SOMETHING_NEW"), ctx(["SOMETHING_NEW"]),
      { whyKey: "rc3_review_check_why_rerun", goToLine: false, approveWithReason: false, afterOthers: false, runAgain: true }],
    ["no run action available", item("UNKNOWN_LOCATION", placed), ctx(["UNKNOWN_LOCATION"], true, false),
      { whyKey: "rc3_review_check_why_override", goToLine: false, approveWithReason: true, afterOthers: false, runAgain: false }],
  ] as const)("%s", (_name, checkItem, context, expected) => {
    expect(checkActions(checkItem, context)).toEqual(expected);
  });

  it("every sentence it can pick has Korean and English text", () => {
    const keys: TranslationKey[] = [
      "rc3_review_check_why_override",
      "rc3_review_check_why_override_only",
      "rc3_review_check_why_rerun",
      "rc3_review_check_why_noedit_warning",
      "rc3_review_reason_after_others",
      "rc3_review_approve_with_reason",
      "rc3_review_run_again",
      "rc3_review_run_again_hint",
      "rc3_review_unplaced_no_id",
      "rc3_script_approve_refused_check_errors",
    ];
    for (const key of keys) for (const language of ["ko", "en"] as const) expect(translate(key, language)).not.toMatch(/^rc3_|^$/);
  });
});
