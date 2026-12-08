"use client";

import { useState } from "react";
import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { callVoiceBible } from "@/lib/rc3/rc3VoiceBible";
import type { Rc3VideoPlan } from "../../services/firestore/types";

/**
 * Audit P1.6 (VOX-09): why a plan was refused for voices. Each listed speaker has no approved Voice
 * Bible voice. The PD approves them in the Voice Bible, or confirms the draft voices they listened to,
 * for this run only and at their current version, then makes the plan again.
 */
export function VoiceGatePanel({
  projectId,
  runId,
  gate,
}: {
  projectId: string;
  runId: string;
  gate: Rc3VideoPlan["voiceGate"];
}) {
  const { t } = useLanguage();
  const [state, setState] = useState<"idle" | "busy" | "done" | "failed">("idle");
  const blocked = gate?.blocked ?? [];
  if (blocked.length === 0) return null;
  const drafts = blocked.filter((b) => b.status === "draft" && b.docId && b.version != null);
  const missing = blocked.some((b) => b.status === "missing");

  const acknowledge = async () => {
    setState("busy");
    try {
      await callVoiceBible("acknowledge", {
        projectId,
        runId,
        profiles: drafts.map((b) => ({ docId: b.docId as string, version: b.version as number })),
      });
      setState("done");
    } catch {
      setState("failed");
    }
  };

  return (
    <div className="space-y-1 rounded border p-2 text-xs border-status-draft/30" data-testid="voice-gate">
      <p className="font-bold text-status-draft">{t("rc3_voice_gate_title")}</p>
      <ul className="list-disc pl-5">
        {blocked.map((b) => {
          // CD-103 fix pass (CD103R-Low-7): the profile's name; "" is an unnamed draft. A plan made before the name was
          // recorded (no field) names the speaker, as before.
          const who = b.name === undefined || b.name === null ? b.speaker : b.name || t("rc3_s3rec_unnamed");
          return (
            <li key={b.speaker}>
              {b.status === "missing"
                ? interpolate(t("rc3_voice_gate_missing"), { speaker: who })
                : interpolate(t("rc3_voice_gate_draft"), { speaker: who, version: b.version ?? 0 })}
            </li>
          );
        })}
      </ul>
      <p className="text-ink-muted">{t("rc3_voice_gate_hint")}</p>
      {drafts.length > 0 && !missing && state !== "done" && (
        <Button variant="outline" className="h-auto px-2 py-0.5 text-xs" disabled={state === "busy"} onClick={() => void acknowledge()}>
          {t("rc3_voice_gate_acknowledge")}
        </Button>
      )}
      {state === "done" && <p className="text-status-completed">{t("rc3_voice_gate_acknowledged")}</p>}
      {state === "failed" && <p className="text-status-failed">{t("rc3_voice_gate_failed")}</p>}
    </div>
  );
}
