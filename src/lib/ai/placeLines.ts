import { findPersonAssoc } from "@/lib/ai/personExclusion";

/**
 * The words sent with a place drawing (#1161). The page route drew RC3 places with these; a background job draws
 * them now, and `mithril-backend/app/workers/handlers/place_text.py` holds the same lines in Python.
 * `mithril-backend/tests/fixtures/place_text_cases.json` holds inputs and the exact text expected, and both sides'
 * tests assert it, so the two copies cannot drift unnoticed.
 */

/** 12-18: the line for an attached place that this one opens onto. */
export function nextDoorLine(name: string): string {
  return (
    `The attached picture is ${name}, a different place that the place to draw opens directly onto. Keep the two ` +
    "consistent where they meet: the same doors and door frames, matching wall and floor finish, colours and light. " +
    "Do not copy the attached picture's framing or what it shows; show the place described above."
  );
}

/** 12-18: the places this one opens onto, by name; a name the person guard refuses is left out, never sent. */
export function connectedLine(names: unknown): string {
  const said = (Array.isArray(names) ? names : [])
    .filter((name): name is string => typeof name === "string" && !!name.trim() && !findPersonAssoc(name))
    .map((name) => name.trim().slice(0, 80))
    .slice(0, 8);
  if (said.length === 0) return "";
  return (
    `\n\nThe place described above opens directly onto: ${said.join("; ")}. A door, doorway or passage in the picture ` +
    "leads there. Show only the place described above, never a second room of its own."
  );
}

/** 12-17: the line that asks for a part of a home drawn from the home's picture. */
export function homeLine(homeName: string): string {
  return (
    `The attached picture is ${homeName}. The place to draw is part of that same home: keep exactly the same ` +
    "wall finish and wallpaper, floor, ceiling, doors and door frames, windows, kitchen fittings, colours and light, " +
    "as if the camera turned to look at this part of that home. Do not copy the attached picture's framing or what " +
    "it shows; show the place described above."
  );
}

/** The "Do not include" line: the picture models take no negative field, so the negatives go in as words. */
export function doNotIncludeLine(negatives: string): string {
  return `\n\nDo not include any of these: ${negatives}`;
}

export interface PlaceTextHome {
  name?: string;
  relation?: "home" | "connected";
}

/** What is sent as text: prompt, connected places, "Do not include", then (when the home's picture is attached) the
 *  same-home or next-door line. */
export function placeText(input: {
  prompt: string;
  negatives?: string | null;
  connected_places?: unknown;
  home?: PlaceTextHome | null;
  home_used?: boolean;
}): string {
  let text = `${input.prompt}${connectedLine(input.connected_places)}`;
  if (input.negatives && input.negatives.trim()) text += doNotIncludeLine(input.negatives.trim());
  if (input.home && input.home_used) {
    const name = (input.home.name ?? "").trim() || "the home";
    text += `\n\n${input.home.relation === "connected" ? nextDoorLine(name) : homeLine(name)}`;
  }
  return text;
}
