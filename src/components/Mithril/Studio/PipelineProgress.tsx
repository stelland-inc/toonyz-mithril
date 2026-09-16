"use client";

import { useEffect, useState } from "react";
import { Check } from "lucide-react";

/**
 * Step-by-step progress list for the guided quick-start pipeline (ingest →
 * adaptation → design → storyboard → propbg → frames). Replaces a bare
 * spinner + "X / Y" counter with a visible list of every stage, a shimmering
 * label for the one currently running, and a live elapsed timer — the same
 * "make a long wait read as shorter" pattern as a chat agent's step trace.
 *
 * Row treatment (badge/ring/pill) matches the reference TaskRows component:
 * a filled circular badge with a pop-in for done steps, an SVG arc (not a
 * bare CSS border-spin) for the active step, and the whole list grouped in
 * one card instead of floating loose on the page background.
 */

/** A real running spinner, not a fixed decorative arc — stroke-dasharray sized
 *  to the ring's own circumference so the gap scales correctly at any size. */
function StepRing({ size = 16 }: { size?: number }) {
  const stroke = 2;
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  return (
    <svg width={size} height={size} style={{ animation: "spin 1s linear infinite" }}>
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="rgba(255,255,255,0.12)" strokeWidth={stroke} />
      <circle
        cx={size / 2}
        cy={size / 2}
        r={r}
        fill="none"
        stroke="#619CD1"
        strokeWidth={stroke}
        strokeLinecap="round"
        strokeDasharray={`${c * 0.3} ${c * 0.7}`}
      />
    </svg>
  );
}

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

/** Cycles through a few honest rephrasings of the same status so a long wait
 *  doesn't stare back at the user with one frozen sentence the whole time.
 *  Keyed off the joined content (not array identity) so a caller re-creating
 *  the same list every render doesn't keep resetting the timer. */
function useRotatingLabel(labels: string[]): string {
  const [index, setIndex] = useState(0);
  const key = labels.join("\u0000");
  useEffect(() => {
    setIndex(0);
    if (labels.length <= 1) return;
    const id = setInterval(() => {
      setIndex((i) => (i + 1) % labels.length);
    }, 4000);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return labels[index] ?? labels[0] ?? "";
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
  /** Fine-grained status text for the active step (e.g. "웹소설 파싱 중").
   *  Pass an array of a few honest rephrasings to have it cycle every 4s
   *  instead of sitting frozen for a long-running step. */
  currentLabel: string | string[];
  /** Optional extra detail under the active step (e.g. chunk progress). */
  detail?: string;
}) {
  const elapsed = useElapsed();
  const labelVariants = Array.isArray(currentLabel) ? currentLabel : [currentLabel];
  const shownLabel = useRotatingLabel(labelVariants);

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
        @keyframes pipeline-badge-pop {
          0% { opacity: 0; transform: scale(0.5); }
          100% { opacity: 1; transform: scale(1); }
        }
        @keyframes pipeline-label-fade-in {
          from { opacity: 0; transform: translateY(2px); }
          to { opacity: 1; transform: translateY(0); }
        }
      `}</style>

      <div className="flex items-center justify-center gap-2 mb-4">
        <span
          key={shownLabel}
          className="text-[14px] font-semibold bg-clip-text text-transparent"
          style={{
            backgroundImage: "linear-gradient(90deg, rgba(255,255,255,0.35) 35%, rgba(255,255,255,1) 50%, rgba(255,255,255,0.35) 65%)",
            backgroundSize: "200% 100%",
            animation: "shimmer-text 1.6s linear infinite, pipeline-label-fade-in 300ms ease-out",
          }}
        >
          {shownLabel}
        </span>
        <span className="font-mono text-[12px] text-white/30 tabular-nums">{elapsed}</span>
      </div>

      <div className="flex flex-col gap-0.5 rounded-2xl border border-white/[0.06] bg-white/[0.02] p-2">
        {steps.map((label, i) => {
          const done = i < currentIndex;
          const active = i === currentIndex;
          return (
            <div
              key={label}
              className="flex items-center gap-2.5 rounded-lg px-2 py-2"
              style={{ animation: `pipeline-pop-in 300ms cubic-bezier(0.23,1,0.32,1) ${i * 70}ms both` }}
            >
              <span className="flex items-center justify-center size-5 shrink-0">
                {done ? (
                  <span
                    className="flex items-center justify-center size-5 rounded-full bg-[#619CD1] text-white"
                    style={{ animation: "pipeline-badge-pop 250ms cubic-bezier(0.23,1,0.32,1) both" }}
                  >
                    <Check size={11} strokeWidth={3.5} />
                  </span>
                ) : active ? (
                  <StepRing />
                ) : (
                  <span className="size-4 rounded-full border-[1.5px] border-white/15" />
                )}
              </span>
              <span
                className={`text-[13px] leading-none transition-colors duration-300 ${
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
