import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../rc3-script/orchestrator/rc3Session";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

// W4: drawing a state sheet waits for one image edit.
export const maxDuration = 120;

/**
 * The PD's story world actions (W1, intent rc3-episodes-have-no-order-or-timeline): the series'
 * episode order and each scene's timeline. Who acted comes from the session, never from the body.
 */
const PATHS = {
  episodes: "episodes",
  order: "episodes/order",
  timeline: "timeline",
  // W2 (intent rc3-entities-have-no-series-identity)
  entities: "entities",
  entityDecision: "entities/decision",
  // W3 (intent rc3-lasting-facts-cannot-change-or-end)
  ledger: "ledger",
  // W4 (intent rc3-lasting-state-never-reaches-the-picture)
  stateSheets: "state-sheets",
  // W7 (intent rc3-abilities-have-no-shape)
  abilities: "abilities",
  // W8 (intent rc3-relationships-and-personas-are-not-data)
  relationships: "relationships",
  identityStates: "identity-states",
  // Intent rc3-one-background-for-every-zone: a background's views for other zones of its place.
  backgroundViews: "background-views",
} as const;

type Action = keyof typeof PATHS;

interface WorldRequestBody {
  action: Action;
  projectId: string;
  order?: string[];
  runId?: string;
  sceneId?: string;
  timeline?: string | null;
  asOf?: Record<string, unknown>;
  decision?: string;
  kind?: string;
  name?: string;
  canonical?: string;
  entryId?: string;
  value?: string;
  detail?: string;
  permanence?: string;
  untilSceneId?: string;
  entityId?: string;
  attribute?: string;
  key?: string;
  sourceRefs?: string[];
  directionId?: string;
  assetId?: string;
  stateKey?: string;
  sheetId?: string;
  abilityId?: string;
  profile?: Record<string, unknown>;
  relationshipId?: string;
  stateId?: string;
  backgroundId?: string;
  viewName?: string;
  description?: string;
}

export async function POST(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;

    const body: WorldRequestBody = await request.json();
    if (!body.action || !(body.action in PATHS) || !body.projectId) {
      return NextResponse.json({ error: "A known action and projectId are required" }, { status: 400 });
    }

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-world/${PATHS[body.action]}`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
        ...correlationHeaders(),
      },
      body: JSON.stringify({
        project_id: body.projectId,
        order: body.order,
        run_id: body.runId,
        scene_id: body.sceneId,
        // null clears the override, so it is sent as is
        timeline: body.timeline,
        as_of: body.asOf,
        action: body.decision,
        kind: body.kind,
        name: body.name,
        canonical: body.canonical,
        entry_id: body.entryId,
        value: body.value,
        detail: body.detail,
        permanence: body.permanence,
        until_scene_id: body.untilSceneId,
        entity_id: body.entityId,
        attribute: body.attribute,
        key: body.key,
        source_refs: body.sourceRefs,
        direction_id: body.directionId,
        asset_id: body.assetId,
        state_key: body.stateKey,
        sheet_id: body.sheetId,
        ability_id: body.abilityId,
        profile: body.profile,
        relationship_id: body.relationshipId,
        state_id: body.stateId,
        background_id: body.backgroundId,
        view_name: body.viewName,
        description: body.description,
        editor_name: session.displayName || session.email || session.userId,
      }),
    });

    const responseText = await response.text();
    let data;
    try {
      data = JSON.parse(responseText);
    } catch (error) {
      Sentry.captureException(error);
      return NextResponse.json(
        unreadableBackend(responseText),
        { status: 502 }
      );
    }

    if (!response.ok) {
      const detail = data.detail;
      if (detail && typeof detail === "object" && !Array.isArray(detail)) {
        return NextResponse.json(
          { error: detail.message || detail.code || "Story world action failed", code: detail.code },
          { status: response.status }
        );
      }
      return NextResponse.json(
        { error: typeof detail === "string" ? detail : "Story world action failed" },
        { status: response.status }
      );
    }

    return NextResponse.json(data);
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error in a story world action:", error);
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "Story world action failed" },
      { status: 500 }
    );
  }
}
