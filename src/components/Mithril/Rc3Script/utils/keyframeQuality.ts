import type { Rc3Frame } from "../../services/firestore/types";

/**
 * Story-world audit 2026-12-17: one keyframe's quality, apart from whether it was drawn. The card showed only that a
 * picture was made and, under it, two checks in their own words ("19 of 19 passed" and the fact check); a picture
 * with the wrong hair read as fine. This reads what the checks already stored on the frame (the plan check
 * `visualQa`, the fact check `visualFacts`) and the other pictures of the scene, and gives each part of the picture a
 * status:
 *
 * - FAIL: it contradicts an approved fact (a hard finding), a person does not look like their approved self (hair,
 *   face, outfit: always FAIL, even where the plan check calls it soft), or a person looks different from another
 *   picture of the same scene.
 * - WARNING: the plan check found a soft difference (screen side, door position, how close two people stand).
 * - NEEDS_REVIEW: the check could not run, or could not tell; or nothing checks this part (`checked: false`), so a
 *   person must look. Visual quality is never checked by the app.
 * - PASS: every question asked about it was answered as expected.
 *
 * Pure: no fetch, no model call. Nothing here holds a video; the fact check does that on the server.
 */

export type Rc3QualityStatus = "pass" | "warning" | "fail" | "needs_review";

export type Rc3QualityCategory =
  | "character"
  | "location"
  | "spatial"
  | "continuity"
  | "prop"
  | "camera"
  | "storytelling"
  | "visual";

export const QUALITY_CATEGORIES: Rc3QualityCategory[] = [
  "character",
  "location",
  "spatial",
  "continuity",
  "prop",
  "camera",
  "storytelling",
  "visual",
];

/** Which part of the picture each check question is about (plan check kinds, then fact check kinds). */
const CATEGORY_OF: Record<string, Rc3QualityCategory> = {
  // plan check (rc3_visual_qa, rc3_world_model.qa_questions, record questions)
  crowd: "character",
  cast: "character",
  identity: "character",
  record_hair: "character",
  record_outfit: "character",
  outfit: "character",
  absent: "character",
  ability: "character",
  place: "location",
  lasting_place: "location",
  opening: "spatial",
  scale: "spatial",
  screen: "continuity",
  lasting: "continuity",
  destroyed: "continuity",
  condition: "continuity",
  holding: "prop",
  camera: "camera",
  story: "storytelling",
  expression: "storytelling",
  posture: "storytelling",
  mouth: "storytelling",
  timing: "storytelling",
  text: "visual",
  effects: "visual",
  natural: "visual",
  // fact check (rc4_visual_facts)
  fact_hair_colour: "character",
  fact_hair_length: "character",
  fact_finish: "location",
  fact_openings: "location",
  fact_door_swing: "spatial",
  fact_door_hinge: "spatial",
  fact_leaf: "spatial",
  fact_beyond_hidden: "spatial",
  fact_door_ahead: "spatial",
  fact_angle: "camera",
};

/** A difference here is about who the person is: a FAIL whatever severity the check gave it. */
const IDENTITY_KINDS = new Set(["identity", "record_hair", "record_outfit", "cast", "crowd", "fact_hair_colour", "fact_hair_length"]);

export const categoryOf = (kind: string | undefined): Rc3QualityCategory | null => (kind && CATEGORY_OF[kind]) || null;

export interface Rc3QualityReason {
  /** `finding`: a check found a difference; `unsure`: it could not tell; `not_run`: it did not run;
   * `not_checked`: nothing asks about this part; `scene_change`: different from another picture of the scene;
   * `accepted`: the owner accepted the picture as it is against the fact check; `moved`: the plan stands someone
   * elsewhere in their place than the previous shot did (the staging needed it), `text` their names. */
  kind: "finding" | "unsure" | "not_run" | "not_checked" | "scene_change" | "accepted" | "moved";
  text: string;
  /** For `scene_change`: the other shot. */
  shotId?: string;
}

export interface Rc3QualityPart {
  category: Rc3QualityCategory;
  status: Rc3QualityStatus;
  /** How many questions were asked about this part (both checks). */
  asked: number;
  /** False when nothing asked about it: its NEEDS_REVIEW means "look yourself", not "the check failed". */
  checked: boolean;
  reasons: Rc3QualityReason[];
}

export interface Rc3KeyframeQuality {
  /** Worst status among the parts that were checked (or whose check could not run); null when no check is stored. */
  overall: Rc3QualityStatus | null;
  parts: Rc3QualityPart[];
}

const RANK: Record<Rc3QualityStatus, number> = { pass: 0, needs_review: 1, warning: 2, fail: 3 };
const worse = (a: Rc3QualityStatus, b: Rc3QualityStatus): Rc3QualityStatus => (RANK[b] > RANK[a] ? b : a);

interface StoredItem {
  id?: string;
  kind?: string;
  severity?: string;
  subject?: string | null;
  about?: string | null;
  names?: string[];
}
interface StoredAnswer {
  id?: string;
  answer?: string;
  choice?: string;
  hair_colour?: string;
  hair_length?: string;
  seen?: string;
}
interface StoredFinding {
  id?: string;
  kind?: string;
  severity?: string;
  question?: string;
  seen?: string;
  /** The plan check's "could not tell" (an unsure or missing answer to a hard question), kept as a soft finding. */
  unsure?: boolean;
}
/** The fact check's unverified questions: objects ({id, kind, …}); an older shape listed the IDs alone. */
type StoredUnverified = string | { id?: string; kind?: string; seen?: string };
/** The parts of a check the frame stores that this reads (more than the card's types name). */
interface StoredCheck {
  items?: StoredItem[];
  answers?: StoredAnswer[];
  findings?: StoredFinding[];
  unverified?: StoredUnverified[];
  imageKey?: string;
}

const stored = (check: unknown): StoredCheck => (check && typeof check === "object" ? (check as StoredCheck) : {});

/** The fact check of the frame's current picture, or undefined: a redraw keeps the earlier picture's check on the frame
 * until the check runs again, and its findings are not about this picture (review M-6). */
const currentFacts = (frame: Rc3Frame | undefined): Rc3Frame["visualFacts"] | undefined => {
  const facts = frame?.visualFacts;
  if (!facts) return undefined;
  const checked = stored(facts).imageKey;
  return checked && checked !== frame?.imageKey ? undefined : facts;
};

/** Each person's hair as the checks saw it in this picture: entity ID → {colour, length}. Fact check first (it asks
 * one fixed set of words), then the plan check's structured answer. */
export function seenHair(frame: Rc3Frame | undefined): Record<string, { colour?: string; length?: string }> {
  const out: Record<string, { colour?: string; length?: string }> = {};
  if (!frame) return out;
  const facts = stored(currentFacts(frame));
  const answers = new Map((facts.answers ?? []).map((a) => [a.id, a]));
  for (const item of facts.items ?? []) {
    const choice = answers.get(item.id)?.choice;
    if (!item.subject || !choice || choice === "unsure") continue;
    const row = (out[item.subject] ??= {});
    if (item.kind === "fact_hair_colour") row.colour ??= choice;
    if (item.kind === "fact_hair_length") row.length ??= choice;
  }
  const qa = stored(frame.visualQa);
  const qaAnswers = new Map((qa.answers ?? []).map((a) => [a.id, a]));
  for (const item of qa.items ?? []) {
    if (item.kind !== "record_hair" || !item.about) continue;
    const answer = qaAnswers.get(item.id);
    if (!answer) continue;
    const row = (out[item.about] ??= {});
    if (answer.hair_colour && answer.hair_colour !== "unsure") row.colour ??= answer.hair_colour;
    if (answer.hair_length && answer.hair_length !== "unsure") row.length ??= answer.hair_length;
  }
  return out;
}

/**
 * The quality of `frame`'s current picture. `scene`: the other frames of its scene, `{shotId, frame}`, in story
 * order; a person whose hair the checks saw differently there is a continuity FAIL here. `nameOf` gives a person's
 * readable name.
 */
export function keyframeQuality(
  frame: Rc3Frame | undefined,
  scene: { shotId: string; frame: Rc3Frame | undefined }[] = [],
  nameOf: (id: string) => string = (id) => id,
): Rc3KeyframeQuality {
  const parts = new Map<Rc3QualityCategory, Rc3QualityPart>(
    QUALITY_CATEGORIES.map((category) => [category, { category, status: "pass", asked: 0, checked: false, reasons: [] }]),
  );
  const mark = (category: Rc3QualityCategory, status: Rc3QualityStatus, reason?: Rc3QualityReason) => {
    const part = parts.get(category)!;
    part.status = worse(part.status, status);
    if (reason) part.reasons.push(reason);
  };
  // Whether any check is stored for this picture (run or not): without one there is no verdict yet.
  let ran = false;

  // The plan check: warn-only on the server; here a hard finding or a person who looks wrong is a FAIL.
  const qa = frame?.visualQa;
  if (qa) {
    const check = stored(qa);
    ran = true;
    if (qa.level === null || qa.error) {
      for (const category of QUALITY_CATEGORIES) {
        if (category !== "visual") mark(category, "needs_review", { kind: "not_run", text: qa.error ?? "" });
      }
    } else {
      const kindOf = new Map((check.items ?? []).map((item) => [item.id, item.kind]));
      for (const item of check.items ?? []) {
        const category = categoryOf(item.kind);
        if (category) {
          const part = parts.get(category)!;
          part.asked += 1;
          part.checked = true;
        }
      }
      for (const answer of check.answers ?? []) {
        const category = categoryOf(kindOf.get(answer.id));
        if (category && answer.answer === "unsure") mark(category, "needs_review", { kind: "unsure", text: answer.seen ?? "" });
      }
      for (const finding of qa.findings ?? []) {
        const category = categoryOf(finding.kind);
        if (!category) continue;
        if ((finding as unknown as StoredFinding).unsure) {
          // review M-4: the check could not tell; that is for a person to look at, never a difference found
          mark(category, "needs_review", { kind: "unsure", text: finding.seen ?? finding.question ?? "" });
          continue;
        }
        const status = finding.severity === "hard" || IDENTITY_KINDS.has(finding.kind) ? "fail" : "warning";
        mark(category, status, { kind: "finding", text: finding.seen ? `${finding.question} — ${finding.seen}` : finding.question });
      }
    }
  }

  // The fact check: hard; the owner may accept a picture as it is (then it is no longer a FAIL, and says so).
  const facts = currentFacts(frame);
  if (facts) {
    const check = stored(facts);
    const accepted = facts.ownerAccepted && facts.ownerAccepted.imageKey === frame?.imageKey ? facts.ownerAccepted : null;
    ran = true;
    if (facts.status === "unchecked") {
      for (const category of QUALITY_CATEGORIES) {
        if (category !== "visual") mark(category, "needs_review", { kind: "not_run", text: facts.error ?? "" });
      }
    } else {
      for (const item of check.items ?? []) {
        const category = categoryOf(item.kind);
        if (category) {
          const part = parts.get(category)!;
          part.asked += 1;
          part.checked = true;
        }
      }
      const kindOf = new Map((check.items ?? []).map((item) => [item.id, item.kind]));
      for (const entry of check.unverified ?? []) {
        // review H-3: the server stores {id, kind, seen}; an ID alone is read through the items
        const id = typeof entry === "string" ? entry : entry?.id;
        const kind = (typeof entry === "object" && entry?.kind) || kindOf.get(id);
        const category = categoryOf(kind);
        const seen = typeof entry === "object" ? entry?.seen : undefined;
        if (category) mark(category, "needs_review", { kind: "unsure", text: seen ?? id ?? "" });
      }
      for (const finding of facts.findings ?? []) {
        const category = categoryOf(finding.kind);
        if (!category) continue;
        const text = finding.seen ? `${finding.question ?? ""} — ${finding.seen}`.trim() : (finding.question ?? "");
        if (accepted) mark(category, "warning", { kind: "accepted", text: `${text} (${accepted.reason})` });
        else mark(category, "fail", { kind: "finding", text });
      }
    }
  }

  // Continuity in the plan: someone the plan had to stand elsewhere than in the previous shot (review C-7).
  const world = frame?.imageKey ? (frame as unknown as { worldModel?: { findings?: { code?: string; entityIds?: string[]; previousShot?: string }[] } }).worldModel : undefined;
  for (const finding of world?.findings ?? []) {
    if (finding.code !== "WORLD_MOVED_SINCE_PREVIOUS") continue;
    mark("continuity", "warning", {
      kind: "moved",
      text: (finding.entityIds ?? []).map(nameOf).join(", "),
      ...(finding.previousShot ? { shotId: finding.previousShot } : {}),
    });
    parts.get("continuity")!.checked = true;
  }

  // Continuity across the scene: the same person, seen with other hair in another picture of the scene.
  if (frame?.imageKey) {
    const here = seenHair(frame);
    for (const other of scene) {
      if (!other.frame?.imageKey || other.frame.imageKey === frame.imageKey) continue;
      const there = seenHair(other.frame);
      for (const [person, mine] of Object.entries(here)) {
        const theirs = there[person];
        if (!theirs) continue;
        const differs = (["colour", "length"] as const).filter((f) => mine[f] && theirs[f] && mine[f] !== theirs[f]);
        if (differs.length === 0) continue;
        const words = differs.map((f) => `${f} ${mine[f]} here, ${theirs[f]} there`).join("; ");
        mark("continuity", "fail", { kind: "scene_change", text: `${nameOf(person)}: hair ${words}`, shotId: other.shotId });
      }
      parts.get("continuity")!.checked = true;
    }
  }

  for (const part of parts.values()) {
    if (!part.checked && part.status === "pass") {
      part.status = "needs_review";
      part.reasons.push({ kind: "not_checked", text: "" });
    }
  }
  const list = QUALITY_CATEGORIES.map((category) => parts.get(category)!);
  if (!ran) return { overall: null, parts: list };
  const overall = list
    .filter((part) => part.checked || part.reasons.some((r) => r.kind !== "not_checked"))
    .reduce<Rc3QualityStatus>((acc, part) => worse(acc, part.status), "pass");
  return { overall, parts: list };
}
