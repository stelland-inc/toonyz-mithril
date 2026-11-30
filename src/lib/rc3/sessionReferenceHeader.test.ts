import { describe, expect, it } from "vitest";
import { SESSION_HEADER, sessionHeader } from "./sessionReferenceHeader";

/** SP-1: the header a decision route sends the backend, only beside the internal secret. */
describe("sessionHeader", () => {
  const id = "0123456789abcdef".repeat(4);

  it("carries the session's ID under the one internal header name", () => {
    expect(SESSION_HEADER).toBe("X-Mithril-Session-Id");
    expect(sessionHeader("secret", id)).toEqual({ "X-Mithril-Session-Id": id });
  });

  it("is nothing without an internal secret or without a session ID", () => {
    for (const [secret, session] of [["", id], ["secret", ""], ["secret", undefined], ["secret", null], ["secret", 7], ["", ""]] as const) {
      expect(sessionHeader(secret, session)).toEqual({});
    }
  });
});
