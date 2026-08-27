"use client";

import { useState } from "react";
import VideoInpaintEditor from "@/components/Mithril/VideoInpaint/VideoInpaintEditor";
import VideoTimelineEditor from "@/components/Mithril/VideoTimeline/VideoTimelineEditor";

type Mode = "inpaint" | "timeline";

const MODES: { id: Mode; label: string }[] = [
  { id: "inpaint", label: "AI Video Edit" },
  { id: "timeline", label: "Timeline" },
];

export default function VideoEditTabs({ projectId }: { projectId: string }) {
  const [mode, setMode] = useState<Mode>("inpaint");

  return (
    <div className="flex flex-col gap-6">
      <div className="mx-auto flex w-fit items-center gap-1 rounded-lg border border-white/10 p-1">
        {MODES.map((m) => (
          <button
            key={m.id}
            onClick={() => setMode(m.id)}
            className={`rounded px-4 py-1.5 text-sm font-medium transition-colors ${
              mode === m.id ? "bg-white text-black" : "text-white/50 hover:text-white"
            }`}
          >
            {m.label}
          </button>
        ))}
      </div>

      {mode === "inpaint" ? (
        <VideoInpaintEditor projectId={projectId} />
      ) : (
        <div className="mx-auto w-full max-w-5xl px-6">
          <VideoTimelineEditor />
        </div>
      )}
    </div>
  );
}
