"use client";

import React, { useState } from "react";
import { Prop } from "./types";

interface PropStyleDebugPanelProps {
  prop: Prop;
}

function ScoreBadge({ score }: { score: number }) {
  const pct = Math.round(score * 100);
  const colorClass =
    score >= 0.75
      ? "bg-green-900/50 text-green-400 border-green-700/50"
      : score >= 0.5
      ? "bg-amber-900/50 text-amber-400 border-amber-700/50"
      : "bg-red-900/50 text-red-400 border-red-700/50";

  return (
    <span className={`text-[10px] px-1.5 py-0.5 rounded border font-bold font-mono ${colorClass}`}>
      {pct}%
    </span>
  );
}

export default function PropStyleDebugPanel({ prop }: PropStyleDebugPanelProps) {
  const [isOpen, setIsOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const [showFullPrompt, setShowFullPrompt] = useState(false);

  const hasStyleData = prop.styleScore !== undefined;
  if (!hasStyleData) return null;

  const score = prop.styleScore!;
  const pass = prop.stylePass;
  const drift = prop.styleDrift;
  const reason = prop.styleReason;
  const anchors = prop.styleAnchorsUsed ?? [];
  const attempts = prop.styleAttempts ?? [];
  const runId = prop.runId;
  const prompt = prop.designSheetPrompt;

  const SKIPPED_REASONS: Record<string, string> = {
    no_anchors: "Scoring skipped — no style anchors configured in Style Profile",
    no_api_key: "Scoring skipped — no Gemini API key available for scorer (set GEMINI_API_KEY in backend .env)",
    scoring_skipped: "Scoring skipped — scorer timed out or threw an error (check backend logs)",
  };
  const skippedMessage = reason ? SKIPPED_REASONS[reason] : undefined;

  const copyRunId = () => {
    if (!runId) return;
    navigator.clipboard.writeText(runId).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  };

  return (
    <div className="mt-2 border border-gray-700/60 rounded bg-gray-900/40">
      {/* Toggle row */}
      <button
        onClick={() => setIsOpen((v) => !v)}
        className="w-full flex items-center gap-2 px-3 py-1.5 hover:bg-gray-800/40 transition-colors rounded text-left"
      >
        <svg
          xmlns="http://www.w3.org/2000/svg"
          className="w-3.5 h-3.5 text-gray-500"
          fill="none"
          viewBox="0 0 24 24"
          strokeWidth={1.5}
          stroke="currentColor"
        >
          <path
            strokeLinecap="round"
            strokeLinejoin="round"
            d="M7.5 14.25v2.25m3-4.5v4.5m3-6.75v6.75m3-9v9M6 20.25h12A2.25 2.25 0 0 0 20.25 18V6A2.25 2.25 0 0 0 18 3.75H6A2.25 2.25 0 0 0 3.75 6v12A2.25 2.25 0 0 0 6 20.25Z"
          />
        </svg>
        <span className="text-[10px] font-bold text-gray-400 uppercase tracking-wide">Style Score</span>
        <ScoreBadge score={score} />
        {skippedMessage ? (
          <span className="text-[10px] text-gray-500 italic">skipped</span>
        ) : !pass ? (
          <span className="text-[10px] text-amber-400 font-bold">drift</span>
        ) : null}
        <svg
          xmlns="http://www.w3.org/2000/svg"
          className={`w-3 h-3 text-gray-500 ml-auto transition-transform ${isOpen ? "rotate-180" : ""}`}
          fill="none"
          viewBox="0 0 24 24"
          strokeWidth={2}
          stroke="currentColor"
        >
          <path strokeLinecap="round" strokeLinejoin="round" d="m19 9-7 7-7-7" />
        </svg>
      </button>

      {/* Expanded panel */}
      {isOpen && (
        <div className="px-3 pb-3 space-y-3 border-t border-gray-700/40">
          {/* Skipped scoring notice */}
          {skippedMessage && (
            <div className="pt-2 text-[10px] text-yellow-400 bg-yellow-900/20 border border-yellow-700/30 rounded px-2 py-1.5">
              {skippedMessage}
            </div>
          )}

          {/* Score + pass/fail */}
          {!skippedMessage && (
            <div className="flex items-center gap-2 pt-2">
              <span className="text-xs text-gray-400">Consistency score:</span>
              <ScoreBadge score={score} />
              <span className={`text-[10px] font-bold ${pass ? "text-green-400" : "text-red-400"}`}>
                {pass ? "PASS" : "FAIL"}
              </span>
            </div>
          )}

          {/* Drift description */}
          {drift && (
            <div className="text-xs text-amber-300 bg-amber-900/20 border border-amber-700/30 rounded px-2 py-1.5">
              {drift}
            </div>
          )}

          {/* Anchor thumbnails used */}
          {anchors.length > 0 && (
            <div className="space-y-1">
              <p className="text-[10px] font-bold text-gray-500 uppercase tracking-wide">Anchors used</p>
              <div className="flex flex-wrap gap-1.5">
                {anchors.map((url, i) => (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    key={url}
                    src={url}
                    alt={`Anchor ${i + 1}`}
                    className="w-10 h-10 object-cover rounded border border-gray-600"
                  />
                ))}
              </div>
            </div>
          )}

          {/* Prompt */}
          {prompt && (
            <div className="space-y-1">
              <p className="text-[10px] font-bold text-gray-500 uppercase tracking-wide">Prompt</p>
              <p className="text-[10px] text-gray-400 leading-relaxed font-mono whitespace-pre-wrap">
                {showFullPrompt ? prompt : prompt.slice(0, 200)}
                {prompt.length > 200 && (
                  <button
                    className="ml-1 text-teal-400 hover:text-teal-300"
                    onClick={() => setShowFullPrompt((v) => !v)}
                  >
                    {showFullPrompt ? " show less" : "… show more"}
                  </button>
                )}
              </p>
            </div>
          )}

          {/* run_id */}
          {runId && (
            <div className="flex items-center gap-2">
              <span className="text-[10px] font-bold text-gray-500 uppercase tracking-wide">run_id</span>
              <span className="text-[10px] font-mono text-gray-500 truncate max-w-[140px]">{runId}</span>
              <button
                onClick={copyRunId}
                className="text-[10px] text-teal-400 hover:text-teal-300"
              >
                {copied ? "copied!" : "copy"}
              </button>
            </div>
          )}

          {/* Attempt history */}
          {attempts.length > 0 && (
            <div className="space-y-1.5">
              <p className="text-[10px] font-bold text-gray-500 uppercase tracking-wide">
                Attempt history ({attempts.length})
              </p>
              <div className="space-y-1.5">
                {attempts.map((attempt) => (
                  <AttemptRow key={attempt.attempt_number} attempt={attempt} />
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function AttemptRow({
  attempt,
}: {
  attempt: {
    attempt_number: number;
    prompt: string;
    output_url: string;
    style_score: number;
    style_pass: boolean;
    drift_description: string;
  };
}) {
  const [open, setOpen] = useState(false);
  const pct = Math.round(attempt.style_score * 100);
  const colorClass = attempt.style_pass
    ? "text-green-400"
    : attempt.style_score >= 0.5
    ? "text-amber-400"
    : "text-red-400";

  return (
    <div className="border border-gray-700/40 rounded bg-gray-800/40">
      <button
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center gap-2 px-2 py-1 hover:bg-gray-700/30 transition-colors text-left rounded"
      >
        <span className="text-[10px] text-gray-500">#{attempt.attempt_number}</span>
        <span className={`text-[10px] font-bold font-mono ${colorClass}`}>{pct}%</span>
        {attempt.drift_description && (
          <span className="text-[10px] text-gray-500 truncate flex-1">
            {attempt.drift_description.slice(0, 60)}
          </span>
        )}
        <svg
          xmlns="http://www.w3.org/2000/svg"
          className={`w-3 h-3 text-gray-500 transition-transform ${open ? "rotate-180" : ""}`}
          fill="none"
          viewBox="0 0 24 24"
          strokeWidth={2}
          stroke="currentColor"
        >
          <path strokeLinecap="round" strokeLinejoin="round" d="m19 9-7 7-7-7" />
        </svg>
      </button>
      {open && (
        <div className="px-2 pb-2 space-y-1.5 border-t border-gray-700/30">
          {attempt.output_url && (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={attempt.output_url}
              alt={`Attempt ${attempt.attempt_number} output`}
              className="w-full max-w-[120px] rounded border border-gray-600 mt-1.5"
            />
          )}
          {attempt.drift_description && (
            <p className="text-[10px] text-amber-300">{attempt.drift_description}</p>
          )}
          <p className="text-[10px] text-gray-500 font-mono whitespace-pre-wrap leading-relaxed">
            {attempt.prompt.slice(0, 300)}
            {attempt.prompt.length > 300 && "…"}
          </p>
        </div>
      )}
    </div>
  );
}
