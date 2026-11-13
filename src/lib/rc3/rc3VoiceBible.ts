/**
 * Audio V1 (intent rc3-voices-have-no-identity): the Series Voice Bible. Mirrors the backend
 * `RC3_VOICE_BIBLE_ENABLED` and `RC3_VOICE_DESIGN_ENABLED` (paid); both off by default. Every
 * write goes through the backend, which versions the profile and checks shared voices.
 */
export function isRc3VoiceBibleEnabled(): boolean {
  return process.env.NEXT_PUBLIC_RC3_VOICE_BIBLE_ENABLED === 'true';
}

export function isRc3VoiceDesignEnabled(): boolean {
  return isRc3VoiceBibleEnabled() && process.env.NEXT_PUBLIC_RC3_VOICE_DESIGN_ENABLED === 'true';
}

export type VoiceBibleAction = 'seed' | 'voice' | 'traits' | 'approve' | 'design' | 'pick';

export interface VoiceBibleBody {
  projectId: string;
  docId?: string;
  masterId?: string;
  voiceId?: string;
  reason?: string;
  traits?: Record<string, string>;
  languages?: { primary: string; secondary: string[] };
  /** Audio V2: how far a line's delivery may move the voice. */
  expressiveness?: 'robust' | 'natural' | 'creative';
  previewText?: string;
  generatedVoiceId?: string;
}

/** A refused action: `code` is the backend's reason (e.g. `shared_voice`). */
export class VoiceBibleError extends Error {
  constructor(
    message: string,
    readonly code: string | null
  ) {
    super(message);
  }
}

export async function callVoiceBible<T = Record<string, unknown>>(
  action: VoiceBibleAction,
  body: VoiceBibleBody
): Promise<T> {
  const response = await fetch('/api/rc3-voice-bible/orchestrator', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action, ...body }),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new VoiceBibleError(data.error || `Voice Bible ${action} failed`, data.code ?? null);
  }
  return data as T;
}
