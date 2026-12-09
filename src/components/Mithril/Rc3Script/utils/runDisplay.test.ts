import { describe, expect, it } from "vitest";
import type { Rc3Run } from "../../services/firestore/types";
import { isStoppedRun, runDisplay, runErrorStage, runErrorText, STOPPED_MESSAGE } from "./runDisplay";

type R = Pick<Rc3Run, "id" | "status" | "error">;

const run = (id: string, status: Rc3Run["status"], error: Rc3Run["error"] = null): R => ({ id, status, error });
const stopped = (id: string) => run(id, "failed", { stage: null, message: "cancelled" });
const crashed = (id: string) =>
  run(id, "failed", { stage: null, message: "IndexError: list index out of range" });
// The reaper's text (`runtime/reaper.py:76`), written as a plain string (spec fact 12).
const LOST = "The worker running this job stopped 3 times; it was not finished. Start it again.";

describe("runErrorText / runErrorStage (R1b)", () => {
  it("reads both shapes the backend writes", () => {
    expect(runErrorText({ error: "lost" })).toBe("lost");
    expect(runErrorText({ error: { stage: "rc3_adaptation_script", message: "schema broke" } })).toBe("schema broke");
    expect(runErrorText({ error: null })).toBe("");
    expect(runErrorStage({ error: { stage: "rc3_adaptation_script", message: "x" } })).toBe("rc3_adaptation_script");
    expect(runErrorStage({ error: { stage: null, message: "x" } })).toBeNull();
    expect(runErrorStage({ error: "lost" })).toBeNull();
    expect(runErrorStage({ error: null })).toBeNull();
  });

  it("counts a string \"cancelled\" as stopped and a reaped run as failed", () => {
    expect(isStoppedRun(run("a", "failed", "cancelled"))).toBe(true);
    const reaped = run("b", "failed", LOST);
    expect(runDisplay(reaped, [reaped]).kind).toBe("failed");
    expect(runErrorText(reaped)).toBe(LOST);
  });
});

describe("isStoppedRun (R1)", () => {
  it("pins the handler's message", () => {
    expect(STOPPED_MESSAGE).toBe("cancelled");
  });

  it("is true only for failed with \"cancelled\"", () => {
    expect(isStoppedRun(stopped("a"))).toBe(true);
    expect(isStoppedRun(crashed("a"))).toBe(false);
    expect(isStoppedRun(run("a", "failed", null))).toBe(false);
    for (const status of ["blocked", "ready", "running"] as const) {
      expect(isStoppedRun(run("a", status, { stage: null, message: "cancelled" }))).toBe(false);
    }
  });
});

describe("runDisplay kinds (R2)", () => {
  it.each([
    [run("a", "running"), "running", "running", "rc3_script_status_running"],
    [run("a", "ready"), "ready", "ready", "rc3_script_status_ready"],
    [run("a", "blocked"), "blocked", "blocked", "rc3_script_status_blocked"],
    [crashed("a"), "failed", "blocked", "rc3_script_status_failed"],
    [stopped("a"), "stopped", "neutral", "rc3_script_status_stopped"],
  ] as const)("%o", (r, kind, tone, labelKey) => {
    expect(runDisplay(r, [r])).toEqual({ kind, tone, labelKey, superseded: false });
  });

  it("never uses the failed tone", () => {
    for (const r of [run("a", "running"), run("a", "ready"), run("a", "blocked"), crashed("a"), stopped("a")]) {
      expect(runDisplay(r, [r]).tone).not.toBe("failed");
    }
  });
});

describe("superseded (R3)", () => {
  it("is false for the newest run", () => {
    const list = [run("n", "blocked"), run("o", "ready")];
    expect(runDisplay(list[0], list).superseded).toBe(false);
  });

  it("is true for an unfinished run with a ready run before it", () => {
    for (const r of [run("x", "blocked"), crashed("x"), stopped("x")]) {
      const list = [run("n", "ready"), run("m", "blocked"), r];
      expect(runDisplay(r, list).superseded).toBe(true);
    }
  });

  it("is false when only unfinished or running runs are before it", () => {
    const r = run("x", "blocked");
    const list = [run("n", "running"), crashed("m"), stopped("s"), run("b", "blocked"), r];
    expect(runDisplay(r, list).superseded).toBe(false);
  });

  it("is always false for ready and running runs", () => {
    const list = [run("n", "ready"), run("r", "ready"), run("q", "running")];
    expect(runDisplay(list[1], list).superseded).toBe(false);
    expect(runDisplay(list[2], list).superseded).toBe(false);
  });

  it("is false for a run not in the list", () => {
    expect(runDisplay(run("x", "blocked"), [run("n", "ready")]).superseded).toBe(false);
  });
});

describe("sandbox histories, newest first (R4)", () => {
  it("Ti6STiVF part 0: the five blocked runs are muted, no ready run is", () => {
    const statuses = ["ready", "blocked", "blocked", "blocked", "ready", "ready", "blocked", "blocked"] as const;
    const list = statuses.map((status, i) => run(`r${i}`, status));
    const shown = list.map((r) => runDisplay(r, list));
    expect(shown.filter((d) => d.superseded)).toHaveLength(5);
    shown.forEach((d, i) => expect(d.superseded).toBe(statuses[i] === "blocked"));
  });

  it("Giyz18b5 part 0: the stopped run is stopped and muted", () => {
    const list = [run("ready", "ready"), stopped("5b6782a9")];
    expect(runDisplay(list[1], list)).toMatchObject({ kind: "stopped", superseded: true });
  });

  it("X4NtOFTy part 0: the crash is failed and muted", () => {
    const list = [run("ready", "ready"), crashed("7d42dfe9")];
    expect(runDisplay(list[1], list)).toMatchObject({ kind: "failed", superseded: true });
  });
});

describe("newest unfinished run (R5)", () => {
  it("keeps full colour", () => {
    const list = [crashed("n"), run("o", "ready")];
    expect(runDisplay(list[0], list)).toMatchObject({ kind: "failed", tone: "blocked", superseded: false });
  });
});
