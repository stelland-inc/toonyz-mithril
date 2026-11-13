/**
 * Audio V5 (intent rc3-audio-ships-unchecked-and-costs-a-render-to-fix): mirrors the backend
 * `RC3_REVOICE_ENABLED`; off by default. A re-voice voices a finished clip's line again onto its
 * stored raw render (TTS and STT only, never a Seedance render).
 */
export function isRc3RevoiceEnabled(): boolean {
  return process.env.NEXT_PUBLIC_RC3_REVOICE_ENABLED === 'true';
}
