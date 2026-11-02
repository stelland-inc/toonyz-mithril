// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import QuickstartGate from "./QuickstartGate";

const mockReplace = vi.fn();
const mockProject = vi.fn();

vi.mock("next/navigation", () => ({ useRouter: () => ({ replace: mockReplace }) }));
vi.mock("@/contexts/ProjectContext", () => ({ useProject: () => mockProject() }));

beforeEach(() => mockReplace.mockReset());
afterEach(cleanup);

describe("QuickstartGate", () => {
  it.each(["text-to-video-rc3", "webnovel-trailer-rc3"])("sends a %s project to the stepper", (projectType) => {
    mockProject.mockReturnValue({ currentProject: { id: "p1", projectType } });
    render(<QuickstartGate><div>ingest</div></QuickstartGate>);
    expect(screen.queryByText("ingest")).toBeNull();
    expect(mockReplace).toHaveBeenCalledWith("/mithril?project=p1");
  });

  it.each(["webnovel-trailer", "text-to-video"])("renders quick-start for an A %s project", (projectType) => {
    mockProject.mockReturnValue({ currentProject: { id: "p1", projectType } });
    render(<QuickstartGate><div>ingest</div></QuickstartGate>);
    expect(screen.getByText("ingest")).toBeTruthy();
    expect(mockReplace).not.toHaveBeenCalled();
  });
});
