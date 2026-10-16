"use client";

import { useEffect, useState } from "react";
import { ThinkingOrb } from "thinking-orbs";

/**
 * The story-adaptation "agent is thinking" card. Was a static chat bubble —
 * avatar + name + a shimmering label, nothing else moved except the shimmer
 * itself, which read as stuck/unresponsive on a call that can run a while.
 *
 * Adds what a long wait actually needs to not feel stuffy: a live elapsed
 * timer (proves it's still working, not frozen) and a collapsible trace row
 * with a connecting line, matching the reference "expandable agent trace"
 * pattern. It does NOT fabricate fake completed sub-steps — the backend only
 * reports one coarse "running" phase for adaptation, so the trace shows one
 * honest in-progress row (a pulsing dot, not a checkmark) rather than
 * inventing steps that didn't verifiably happen.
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

export default function AgentThinking({
  label,
  description,
}: {
  /** Current phase label, e.g. "스토리를 각색하는 중". */
  label: string;
  /** Shown in the expanded trace row — what this wait is actually for. */
  description: string;
}) {
  const elapsed = useElapsed();
  const [manualExpanded, setManualExpanded] = useState<boolean | null>(null);
  const expanded = manualExpanded ?? true;

  return (
    <div className="w-full text-left">
      <style>{`
        @keyframes qc-shimmer { 0% { background-position: 200% 0; } 100% { background-position: -200% 0; } }
        @keyframes qc-fade-up { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: translateY(0); } }
      `}</style>
      <div className="rounded-2xl border border-white/[0.14] bg-[#0E0E0E]/90 backdrop-blur-xl overflow-hidden shadow-[0_30px_90px_rgba(0,0,0,0.55)]">
        <div className="flex items-center gap-2.5 px-5 py-3.5">
          <div className="w-6 h-6 rounded-full bg-[#619CD1]/15 flex items-center justify-center flex-shrink-0 overflow-hidden">
            <ThinkingOrb state="working" size={20} theme="dark" />
          </div>
          <span className="text-[14px] font-semibold text-white">Mithril</span>
        </div>

        <button
          type="button"
          aria-expanded={expanded}
          onClick={() => setManualExpanded((current) => !(current ?? true))}
          className="flex w-full items-center gap-2.5 px-5 py-1 pb-4 text-left transition-colors hover:bg-white/[0.03]"
        >
          <span
            className="flex-1 text-[13px] font-medium bg-clip-text text-transparent"
            style={{
              backgroundImage: "linear-gradient(90deg, rgba(255,255,255,0.35) 35%, rgba(255,255,255,1) 50%, rgba(255,255,255,0.35) 65%)",
              backgroundSize: "200% 100%",
              animation: "qc-shimmer 1.6s linear infinite",
            }}
          >
            {label}
          </span>
          <span className="font-mono text-[11px] text-white/30 tabular-nums">{elapsed}</span>
          <svg
            width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2"
            strokeLinecap="round" strokeLinejoin="round" className="text-white/30 transition-transform duration-300 shrink-0"
            style={{ transform: expanded ? "rotate(180deg)" : "rotate(0)" }}
          >
            <path d="M6 9l6 6 6-6" />
          </svg>
        </button>

        <div
          className="grid transition-[grid-template-rows,opacity] duration-300"
          style={{ gridTemplateRows: expanded ? "1fr" : "0fr", opacity: expanded ? 1 : 0 }}
        >
          <div className="overflow-hidden">
            <div className="relative mx-5 mb-4 pl-4">
              <span aria-hidden className="absolute left-[3px] top-1 bottom-1 w-px bg-white/10" />
              <div className="flex items-center gap-2" style={{ animation: "qc-fade-up 300ms cubic-bezier(0.23,1,0.32,1) both" }}>
                <span className="relative flex size-2 shrink-0">
                  <span className="absolute inline-flex h-full w-full rounded-full bg-[#619CD1] opacity-60 animate-ping" />
                  <span className="relative inline-flex size-2 rounded-full bg-[#619CD1]" />
                </span>
                <span className="text-[12.5px] text-white/50">{description}</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
