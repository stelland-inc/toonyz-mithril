"use client";

import { useEffect, useState } from "react";
import { Check } from "lucide-react";

/**
 * Step-by-step progress list for the guided quick-start pipeline (ingest →
 * adaptation → design → storyboard → propbg → frames). Replaces a bare
 * spinner + "X / Y" counter with a visible list of every stage, a shimmering
 * label for the one currently running, and a live elapsed timer — the same
 * "make a long wait read as shorter" pattern as a chat agent's step trace.
 */

function useElapsed() {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const id = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(id);
  }, []);
  const mm = Math.floor(seconds / 60);
  const ss = seconds % 60;
  return mm > 0 ? `${mm}:${String(ss).padStart(2, "0")}` : `${ss}s`;
}

export default function PipelineProgress({
  steps,
  currentIndex,
  currentLabel,
  detail,
}: {
  /** Every step's display label, in pipeline order. */
  steps: string[];
  /** Index into `steps` of the step currently running. */
  currentIndex: number;
  /** Fine-grained status text for the active step (e.g. "웹소설 파싱 중"). */
  currentLabel: string;
  /** Optional extra detail under the active step (e.g. chunk progress). */
  detail?: string;
}) {
  const elapsed = useElapsed();

  return (
    <div className="w-full max-w-xs mx-auto">
      <style>{`
        @keyframes shimmer-text {
          0% { background-position: 200% 0; }
          100% { background-position: -200% 0; }
        }
        @keyframes pipeline-pop-in {
          from { opacity: 0; transform: translateY(6px); }
          to { opacity: 1; transform: translateY(0); }
        }
      `}</style>

      <div className="flex items-center justify-center gap-2 mb-4">
        <span
          className="text-[14px] font-semibold bg-clip-text text-transparent"
          style={{
            backgroundImage: "linear-gradient(90deg, rgba(255,255,255,0.35) 35%, rgba(255,255,255,1) 50%, rgba(255,255,255,0.35) 65%)",
            backgroundSize: "200% 100%",
            animation: "shimmer-text 1.6s linear infinite",
          }}
        >
          {currentLabel}
        </span>
        <span className="font-mono text-[12px] text-white/30 tabular-nums">{elapsed}</span>
      </div>

      <div className="flex flex-col gap-1.5">
        {steps.map((label, i) => {
          const done = i < currentIndex;
          const active = i === currentIndex;
          return (
            <div
              key={label}
              className="flex items-center gap-2.5 rounded-lg px-2.5 py-1.5"
              style={{ animation: `pipeline-pop-in 300ms cubic-bezier(0.23,1,0.32,1) ${i * 70}ms both` }}
            >
              <span className="flex items-center justify-center size-4 shrink-0">
                {done ? (
                  <Check size={13} strokeWidth={3} className="text-[#619CD1]" />
                ) : active ? (
                  <span className="size-3 rounded-full border-[1.5px] border-white/15 border-t-[#619CD1] animate-spin" />
                ) : (
                  <span className="size-1.5 rounded-full bg-white/15" />
                )}
              </span>
              <span
                className={`text-[13px] leading-none ${
                  done ? "text-white/45" : active ? "text-white font-medium" : "text-white/25"
                }`}
              >
                {label}
              </span>
            </div>
          );
        })}
      </div>

      {detail && (
        <p className="font-mono text-[11px] text-white/30 text-center mt-3">{detail}</p>
      )}
    </div>
  );
}
