import { describe, expect, it } from "vitest";
import golden from "../../../../mithril-backend/tests/fixtures/person_exclusion_golden.json";
import { findPersonAssoc, personAssocSentences, stripPersonAssoc } from "../personExclusion";

describe("personExclusion", () => {
  it("flags an affirmative person reference", () => {
    expect(findPersonAssoc("A hand rests on the table.")).toBe("hand");
  });

  it("allows approved negation wording", () => {
    expect(findPersonAssoc("An empty hall, no people, no characters.")).toBeNull();
  });

  it("allows a negated list, as the bg template writes it (2026-11-13 run)", () => {
    expect(
      findPersonAssoc("2D 한국 웹툰풍. Background art, environment only, no characters or people. A meadow.")
    ).toBeNull();
    expect(findPersonAssoc("No people, figures or silhouettes anywhere.")).toBeNull();
    expect(findPersonAssoc("An alley without people, nor crowds.")).toBeNull();
    expect(findPersonAssoc("A room free of people.")).toBeNull();
    expect(findPersonAssoc("no characters, no people, no humans, no figures")).toBeNull();
  });

  it("does not let a negation hide an affirmative person after it", () => {
    expect(findPersonAssoc("No people, but a man waits by the gate.")).toBe("man");
    expect(findPersonAssoc("No characters and children playing in the yard.")).toBe("children");
    expect(findPersonAssoc("No people or a woman at the window.")).toBe("woman");
  });

  it("flags plural person words", () => {
    expect(findPersonAssoc("Two characters stand at the door.")).toBe("characters");
    expect(findPersonAssoc("Children run along the river.")).toBe("children");
    expect(findPersonAssoc("Footprints lead into the snow.")).toBe("footprints");
    // Word boundaries still hold for look-alikes.
    expect(findPersonAssoc("Polished surfaces and a door handle.")).toBeNull();
  });

  it("keeps the template's negation sentence when stripping (no person drawn)", () => {
    const prompt = "Background art, environment only, no characters or people. A man sits on the bench.";
    expect(stripPersonAssoc(prompt)).toBe("Background art, environment only, no characters or people.");
  });

  it("does not treat 'a body of water' as a person", () => {
    expect(findPersonAssoc("A quiet body of water reflects the moon.")).toBeNull();
    expect(findPersonAssoc("Two bodies of water meet at the bridge.")).toBeNull();
  });

  it("still flags a bare 'body'", () => {
    expect(findPersonAssoc("A body lies on the floor.")).toBe("body");
  });

  it("strips only the sentences that mention a person", () => {
    const out = stripPersonAssoc("A stone courtyard at dusk. A man stands by the well. Moss covers the walls.");
    expect(out).toBe("A stone courtyard at dusk. Moss covers the walls.");
    expect(findPersonAssoc(out)).toBeNull();
  });

  it("returns the original text when nothing would remain", () => {
    expect(stripPersonAssoc("A man stands there.")).toBe("A man stands there.");
  });
});

describe("personAssocSentences", () => {
  it("returns the sentences that name a person", () => {
    expect(
      personAssocSentences("A stone courtyard at dusk. A man stands by the well. Moss covers the walls.")
    ).toEqual(["A man stands by the well."]);
  });

  it("returns every offending sentence, split on newlines and semicolons too", () => {
    expect(personAssocSentences("A hall; a woman waits.\nA hand on the rail. Dust.")).toEqual([
      "a woman waits.",
      "A hand on the rail.",
    ]);
  });

  it("ignores negated wording", () => {
    expect(personAssocSentences("An empty hall. No people, no characters.")).toEqual([]);
  });

  it("is empty for a benign prompt", () => {
    expect(personAssocSentences("A quiet body of water reflects the moon.")).toEqual([]);
  });

  it("agrees with stripPersonAssoc: removing the listed sentences leaves a clean prompt", () => {
    const text = "Rooftops at night. A figure watches. Rain falls.";
    const stripped = stripPersonAssoc(text);
    for (const s of personAssocSentences(text)) expect(stripped).not.toContain(s);
  });

  it("gives the same verdicts as the backend guard on the shared golden list (audit VIS-01)", () => {
    for (const { text, hit } of golden as { text: string; hit: string | null }[]) {
      expect([text, findPersonAssoc(text)]).toEqual([text, hit]);
    }
  });
});
