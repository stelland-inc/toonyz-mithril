import { describe, expect, it } from "vitest";
import { findPersonAssoc, stripPersonAssoc } from "../personExclusion";

describe("personExclusion", () => {
  it("flags an affirmative person reference", () => {
    expect(findPersonAssoc("A hand rests on the table.")).toBe("hand");
  });

  it("allows approved negation wording", () => {
    expect(findPersonAssoc("An empty hall, no people, no characters.")).toBeNull();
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
