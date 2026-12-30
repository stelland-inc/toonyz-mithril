import { findPersonAssoc } from "@/lib/ai/personExclusion";

/**
 * The words sent with a place drawing (#1161). The page route drew RC3 places with these; a background job draws
 * them now, and `mithril-backend/app/workers/handlers/place_text.py` holds the same lines in Python.
 * `place_text_cases.json` and `place_text_comic_cases.json` in `mithril-backend/tests/fixtures/` hold inputs and the exact
 * text expected, and both sides' tests assert it, so the two copies cannot drift unnoticed.
 */

/** 12-18: the line for an attached place that this one opens onto. */
export function nextDoorLine(name: string, subject = "The attached picture", its = "the attached"): string {
  return (
    `${subject} is ${name}, a different place that the place to draw opens directly onto. Keep the two ` +
    "consistent where they meet: the same doors and door frames, matching wall and floor finish, colours and light. " +
    `Do not copy ${its} picture's framing or what it shows; show the place described above.`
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
export function homeLine(homeName: string, subject = "The attached picture", its = "the attached"): string {
  return (
    `${subject} is ${homeName}. The place to draw is part of that same home: keep exactly the same ` +
    "wall finish and wallpaper, floor, ceiling, doors and door frames, windows, kitchen fittings, colours and light, " +
    `as if the camera turned to look at this part of that home. Do not copy ${its} picture's framing or what ` +
    "it shows; show the place described above."
  );
}

/** The "Do not include" line: the picture models take no negative field, so the negatives go in as words. */
export function doNotIncludeLine(negatives: string): string {
  return `\n\nDo not include any of these: ${negatives}`;
}

export const STYLE_LINE =
  "The last attached picture shows the drawing style only: match its line, colouring and shading, not what it shows.";

/** #1209: the line for the comic panels of the place, which are the first pictures. */
export function panelLine(count: number): string {
  const said = count === 1 ? "The first attached picture is a panel" : `The first ${count} attached pictures are panels`;
  return (
    `${said} of the original webtoon showing this place. Draw this same place: the same architecture, ` +
    "layout, furniture, materials, colours and light. Where the description differs from the panels, follow the " +
    "panels. Leave out every person, speech bubble, lettering and effect, and complete what they cover. Do not copy " +
    "the panels' framing."
  );
}

export interface PlaceTextHome {
  name?: string;
  relation?: "home" | "connected";
}

/** What is sent as text: prompt, connected places, "Do not include", the comic panels' line (#1209), then (when the
 *  home's picture is attached) the same-home or next-door line, then the style line. The pictures are attached in the
 *  order panels, home, style. */
export function placeText(input: {
  prompt: string;
  negatives?: string | null;
  connected_places?: unknown;
  home?: PlaceTextHome | null;
  home_used?: boolean;
  panels?: number;
  style?: boolean;
}): string {
  let text = `${input.prompt}${connectedLine(input.connected_places)}`;
  if (input.negatives && input.negatives.trim()) text += doNotIncludeLine(input.negatives.trim());
  if (input.panels) text += `\n\n${panelLine(input.panels)}`;
  if (input.home && input.home_used) {
    const name = (input.home.name ?? "").trim() || "the home";
    const line = input.home.relation === "connected" ? nextDoorLine : homeLine;
    // Beside other pictures, the home is said by its number.
    const named = input.panels || input.style ? ([`Attached picture ${(input.panels ?? 0) + 1}`, "that"] as const) : ([] as const);
    text += `\n\n${line(name, ...named)}`;
  }
  if (input.style) text += `\n\n${STYLE_LINE}`;
  return text;
}
