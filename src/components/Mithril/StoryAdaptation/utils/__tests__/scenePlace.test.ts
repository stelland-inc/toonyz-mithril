import { describe, expect, it } from "vitest";
import type { AdaptationPlaceContext } from "../../../services/firestore/types";
import {
  placeName,
  placeOptions,
  placePatch,
  scenePlaceNeedsAttention,
  scenePlaceState,
} from "../scenePlace";

const context: AdaptationPlaceContext = {
  carriedPlaceId: "L_SUWAN_YARD",
  carriedFromPart: 0,
  partPlaceIds: ["L_TAESEOB_HOUSE", "L_SUWAN_KITCHEN"],
  placeNames: {
    L_SUWAN_YARD: "수완의 집 마당",
    L_TAESEOB_HOUSE: "태섭의 집",
    L_SUWAN_KITCHEN: "수완의 집 주방",
  },
};

describe("scenePlaceState", () => {
  it("is text for a place this part names", () => {
    expect(scenePlaceState({ placeId: "L_TAESEOB_HOUSE", placeSource: "text" }, context)).toBe("text");
  });

  it("is carried for the previous part's last place", () => {
    expect(scenePlaceState({ placeId: "L_SUWAN_YARD", placeSource: "carried" }, context)).toBe("carried");
  });

  it("is outside for an ID the source does not support", () => {
    expect(scenePlaceState({ placeId: "L_GALLERY", placeSource: "outside" }, context)).toBe("outside");
    expect(scenePlaceState({ placeId: "C_SUWAN", placeSource: "outside" }, context)).toBe("outside");
  });

  it("is none when the backend stamped no place", () => {
    expect(scenePlaceState({ placeId: null, placeSource: "none" }, context)).toBe("none");
    expect(scenePlaceState({ placeId: "  ", placeSource: "none" }, context)).toBe("none");
  });

  it("is outside for a carried-looking ID when the part has nothing to carry", () => {
    const first = { ...context, carriedPlaceId: null, carriedFromPart: null };
    expect(scenePlaceState({ placeId: "L_SUWAN_YARD", placeSource: "carried" }, first)).toBe("outside");
  });

  it("recomputes from placeId, ignoring a stale stamp, so an edit clears the badge", () => {
    expect(scenePlaceState({ placeId: "L_TAESEOB_HOUSE", placeSource: "outside" }, context)).toBe("text");
    expect(scenePlaceState({ placeId: "L_GALLERY", placeSource: "text" }, context)).toBe("outside");
  });

  it("is unknown on an old draft: no place data on the scene", () => {
    expect(scenePlaceState({}, context)).toBe("unknown");
    expect(scenePlaceState({ placeId: undefined, placeSource: undefined }, context)).toBe("unknown");
  });

  it("is unknown without a place context", () => {
    expect(scenePlaceState({ placeId: "L_X", placeSource: "text" }, null)).toBe("unknown");
    expect(scenePlaceState({ placeId: "L_X", placeSource: "text" }, undefined)).toBe("unknown");
  });
});

describe("scenePlaceNeedsAttention", () => {
  it("flags only outside and none", () => {
    expect(scenePlaceNeedsAttention("outside")).toBe(true);
    expect(scenePlaceNeedsAttention("none")).toBe(true);
    expect(scenePlaceNeedsAttention("text")).toBe(false);
    expect(scenePlaceNeedsAttention("carried")).toBe(false);
    expect(scenePlaceNeedsAttention("unknown")).toBe(false);
  });
});

describe("placeOptions", () => {
  it("lists this part's places, then the carried one", () => {
    expect(placeOptions(context)).toEqual([
      { id: "L_TAESEOB_HOUSE", name: "태섭의 집", kind: "text" },
      { id: "L_SUWAN_KITCHEN", name: "수완의 집 주방", kind: "text" },
      { id: "L_SUWAN_YARD", name: "수완의 집 마당", kind: "carried" },
    ]);
  });

  it("lists a carried place that this part also names once, as text", () => {
    const both = { ...context, partPlaceIds: ["L_SUWAN_YARD", "L_TAESEOB_HOUSE"] };
    expect(placeOptions(both).map((o) => [o.id, o.kind])).toEqual([
      ["L_SUWAN_YARD", "text"],
      ["L_TAESEOB_HOUSE", "text"],
    ]);
  });

  it("falls back to the ID when the glossary has no name", () => {
    const unnamed = { ...context, placeNames: {} };
    expect(placeOptions(unnamed)[0].name).toBe("L_TAESEOB_HOUSE");
  });

  it("has no options without a context or places", () => {
    expect(placeOptions(null)).toEqual([]);
    expect(placeOptions({ carriedPlaceId: null, carriedFromPart: null, partPlaceIds: [], placeNames: {} })).toEqual([]);
  });
});

describe("placeName", () => {
  it("uses the glossary name, else the ID", () => {
    expect(placeName("L_SUWAN_YARD", context)).toBe("수완의 집 마당");
    expect(placeName("L_GHOST", context)).toBe("L_GHOST");
    expect(placeName("L_GHOST", null)).toBe("L_GHOST");
  });
});

describe("placePatch", () => {
  it("stamps text, carried and none to match scenePlaceState", () => {
    expect(placePatch("L_TAESEOB_HOUSE", context)).toEqual({ placeId: "L_TAESEOB_HOUSE", placeSource: "text" });
    expect(placePatch("L_SUWAN_YARD", context)).toEqual({ placeId: "L_SUWAN_YARD", placeSource: "carried" });
    expect(placePatch(null, context)).toEqual({ placeId: null, placeSource: "none" });
  });

  it("round-trips: a pick leaves a scene that needs no attention", () => {
    const patch = placePatch("L_SUWAN_YARD", context);
    expect(scenePlaceNeedsAttention(scenePlaceState(patch, context))).toBe(false);
  });

  it("keeps a cleared place visible as none, never unknown", () => {
    expect(scenePlaceState(placePatch(null, context), context)).toBe("none");
  });
});
