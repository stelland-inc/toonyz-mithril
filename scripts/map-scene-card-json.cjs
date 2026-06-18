const fs = require("fs");
const path = require("path");

const DEFAULT_INPUT =
  "C:\\Users\\rafii\\Downloads\\DEV_JASON-20260601T082724Z-3-001\\DEV_JASON\\surgeon1_01-010_20260601_데이터라벨링.json";
const DEFAULT_OUTPUT = path.resolve(
  process.cwd(),
  "extracted",
  "surgeon1_scene_required_structure.json"
);

const SOURCE_MASTER_TAB = "06_SOURCE_MASTER_01_사람";
const WEBNOVEL_LABEL_TAB = "07_WEBNOVEL_LABEL_02_AI초안_후PD승인";
const VIDEO_STRUCTURE_TAB = "10_VIDEO_STRUCTURE_MAP_03_AI추천_";
const SCENE_CARD_TAB = "11_SCENE_CARD_04_AI주도";

const inputPath = process.argv[2] || DEFAULT_INPUT;
const outputPath = process.argv[3] || DEFAULT_OUTPUT;

function readJson(filePath) {
  return JSON.parse(fs.readFileSync(filePath, "utf8"));
}

function ensureTab(workbook, tabName) {
  const tab = workbook.tabs?.[tabName];
  if (!tab) {
    throw new Error(`Missing required tab: ${tabName}`);
  }
  return tab;
}

function propName(row, desiredName) {
  const keys = Object.keys(row || {});
  const exact = keys.find((key) => key === desiredName);
  if (exact) return exact;

  const prefixed = keys.find((key) => key.startsWith(`${desiredName}\n`));
  if (prefixed) return prefixed;

  return keys.find((key) => key.startsWith(desiredName));
}

function value(row, desiredName, fallback = "") {
  const key = propName(row, desiredName);
  if (!key) return fallback;
  const raw = row[key];
  if (raw === undefined || raw === null) return fallback;
  return typeof raw === "string" ? raw.trim() : raw;
}

function numberValue(row, desiredName) {
  const raw = value(row, desiredName, "");
  if (raw === "") return null;
  const parsed = Number(raw);
  return Number.isNaN(parsed) ? raw : parsed;
}

function indexBy(rows, fieldName) {
  const map = new Map();
  for (const row of rows) {
    const key = value(row, fieldName);
    if (key) map.set(key, row);
  }
  return map;
}

function normalizeTimeRange(timeRange) {
  return String(timeRange || "").replace(/\s+/g, "");
}

function backfillShortformBracket(labelRow, structureBySceneId) {
  const existing = value(labelRow, "shortform_bracket");
  if (existing) return existing;

  const sceneId = value(labelRow, "scene_id");
  const structureRow = structureBySceneId.get(sceneId);
  if (!structureRow) return "";

  const targetFormat =
    value(labelRow, "target_format") || value(structureRow, "target_format");
  const timeRange = normalizeTimeRange(value(structureRow, "time_range"));

  if (!targetFormat || !timeRange) return "";
  return `${targetFormat}:${timeRange}`;
}

function buildOutput(workbook) {
  const sourceMaster = ensureTab(workbook, SOURCE_MASTER_TAB).data?.[0] || {};
  const labelRows = ensureTab(workbook, WEBNOVEL_LABEL_TAB).data || [];
  const structureRows = ensureTab(workbook, VIDEO_STRUCTURE_TAB).data || [];
  const sceneCardRows = ensureTab(workbook, SCENE_CARD_TAB).data || [];

  const structureBySceneId = indexBy(structureRows, "selected_scene_id");
  const sceneCardBySceneId = indexBy(sceneCardRows, "scene_id");

  const scenes = labelRows.map((labelRow) => {
    const sceneId = value(labelRow, "scene_id");
    const sceneCardRow = sceneCardBySceneId.get(sceneId) || {};

    return {
      scene_id: sceneId,
      source_range: value(labelRow, "source_range"),
      scene_order: numberValue(labelRow, "scene_order"),
      scene_summary: value(labelRow, "scene_summary"),
      scene_purpose:
        value(labelRow, "scene_purpose") || value(sceneCardRow, "scene_purpose"),
      main_emotion:
        value(labelRow, "main_emotion") || value(sceneCardRow, "main_emotion"),
      hook_strength_score: numberValue(labelRow, "hook_strength_score"),
      visual_potential_score: numberValue(labelRow, "visual_potential_score"),
      hook_type: value(labelRow, "hook_type"),
      cliffhanger_type: value(labelRow, "cliffhanger_type"),
      media_grammar: value(labelRow, "media_grammar"),
      shortform_bracket: backfillShortformBracket(
        labelRow,
        structureBySceneId
      ),
      viewer_question: value(labelRow, "viewer_question"),
      must_keep_element:
        value(labelRow, "must_keep_element") ||
        value(sceneCardRow, "must_keep_element"),
      evidence: value(labelRow, "evidence"),
      adaptation_action:
        value(labelRow, "adaptation_action") ||
        value(sceneCardRow, "adaptation_action"),
      target_format:
        value(labelRow, "target_format") || value(sceneCardRow, "target_format"),
      format_role:
        value(labelRow, "format_role") || value(sceneCardRow, "format_role"),
      adaptation_priority: value(labelRow, "adaptation_priority"),
      spoiler_level: value(labelRow, "spoiler_level"),
      ai_confidence: numberValue(labelRow, "ai_confidence"),
      labeler_status:
        value(labelRow, "labeler_status") || value(sceneCardRow, "scene_status"),
      pd_decision: value(labelRow, "pd_decision"),
    };
  });

  scenes.sort((a, b) => {
    const left = typeof a.scene_order === "number" ? a.scene_order : Infinity;
    const right = typeof b.scene_order === "number" ? b.scene_order : Infinity;
    return left - right || String(a.scene_id).localeCompare(String(b.scene_id));
  });

  return {
    project_id: value(sourceMaster, "project_id") || value(labelRows[0], "project_id"),
    title: value(sourceMaster, "title") || workbook.title || "",
    media_type: value(sourceMaster, "media_type") || "webnovel",
    genre: workbook.genre || "",
    scenes,
  };
}

function validateOutput(output) {
  const requiredSceneFields = [
    "scene_id",
    "source_range",
    "scene_order",
    "scene_summary",
    "scene_purpose",
    "main_emotion",
    "hook_strength_score",
    "visual_potential_score",
    "hook_type",
    "cliffhanger_type",
    "media_grammar",
    "shortform_bracket",
    "viewer_question",
    "must_keep_element",
    "evidence",
    "adaptation_action",
    "target_format",
    "format_role",
    "adaptation_priority",
    "spoiler_level",
    "ai_confidence",
    "labeler_status",
    "pd_decision",
  ];

  const missing = [];
  output.scenes.forEach((scene, index) => {
    for (const field of requiredSceneFields) {
      const fieldValue = scene[field];
      if (fieldValue === "" || fieldValue === null || fieldValue === undefined) {
        missing.push({
          scene_index: index,
          scene_id: scene.scene_id || "",
          field,
        });
      }
    }
  });
  return missing;
}

function main() {
  const workbook = readJson(inputPath);
  const output = buildOutput(workbook);
  const missing = validateOutput(output);

  fs.mkdirSync(path.dirname(outputPath), { recursive: true });
  fs.writeFileSync(outputPath, `${JSON.stringify(output, null, 2)}\n`, "utf8");

  console.log(`Wrote ${output.scenes.length} scenes to ${outputPath}`);
  if (missing.length === 0) {
    console.log("All required scene fields are filled.");
  } else {
    console.warn(`Missing required values: ${missing.length}`);
    console.warn(JSON.stringify(missing, null, 2));
  }
}

main();
