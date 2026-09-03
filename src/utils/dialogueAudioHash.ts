/**
 * Content hash for cached dialogue-audio embeds (#801).
 *
 * A minimal TS port of `mithril-backend/app/core/dialogue.py`'s `spoken_text` —
 * strips the speaker-tag / acting-note metadata (e.g. "[C_LEON_TEEN][경멸] ...",
 * "SPEAKER: text") that today's dialogue lines are authored with, so the hash is
 * computed over roughly the same text ElevenLabs actually receives. Exact parity
 * with the backend isn't required for hash *stability* — any deterministic
 * stripping works — but it keeps an edit to only the stripped-out metadata from
 * spuriously invalidating the cache.
 */

const LEADING_BRACKET = /^\s*\[([^\]]*)\]\s*/;
const SPEAKER_COLON = /^\s*([^:\n]{1,40}):\s*/;
const SENTENCE_PUNCT = /[.!?…。！？]/;

function hasSpeech(text: string): boolean {
  return /\w/u.test(text);
}

/**
 * Strip leading speaker/emotion metadata from a raw storyboard dialogue line,
 * leaving (best-effort) only the text that should be spoken.
 */
export function spokenText(raw: string): string {
  const original = (raw ?? '').trim();
  if (!original) return '';

  let text = original;

  // 1. Leading bracket groups: "[C_LEON_TEEN][경멸] ..."
  let match: RegExpMatchArray | null;
  while ((match = text.match(LEADING_BRACKET))) {
    text = text.slice(match[0].length);
  }

  // 2. Speaker prefix ending in a colon: "SPEAKER: text" / "윤보해 [울먹이며]: text"
  match = text.match(SPEAKER_COLON);
  if (match && !SENTENCE_PUNCT.test(match[1])) {
    text = text.slice(match[0].length);
  }

  // 3. An emotion tag can follow the colon: "SPEAKER: [한숨 쉬며] text" — stop if
  //    stripping would leave nothing speakable.
  while ((match = text.match(LEADING_BRACKET))) {
    if (!hasSpeech(text.slice(match[0].length))) break;
    text = text.slice(match[0].length);
  }

  // 4. Spoken content wrapped in parens covering the whole remaining line.
  const trimmed = text.trim();
  if (trimmed.startsWith('(') && trimmed.endsWith(')')) {
    let depth = 0;
    let closesEarly = false;
    for (let i = 0; i < trimmed.length; i++) {
      if (trimmed[i] === '(') depth += 1;
      else if (trimmed[i] === ')') {
        depth -= 1;
        if (depth === 0 && i !== trimmed.length - 1) {
          closesEarly = true;
          break;
        }
      }
    }
    if (!closesEarly && depth === 0) {
      text = trimmed.slice(1, -1).trim();
    } else {
      text = trimmed;
    }
  } else {
    text = trimmed;
  }

  // 5. A lone bracketed word is the line itself — drop only the brackets.
  text = text.replace(/^\[([^\]]*)\]/, '$1');

  if (!text.trim()) {
    // Nothing recognisable left — speak the original rather than nothing.
    return original;
  }

  return text.trim();
}

async function sha256Hex(input: string): Promise<string> {
  const encoded = new TextEncoder().encode(input);
  const digest = await crypto.subtle.digest('SHA-256', encoded);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
}

/**
 * Content hash of (dialogue text, voiceId), used to skip a redundant ElevenLabs
 * synth call on a video regen with unchanged dialogue/voice.
 */
export async function computeDialogueAudioHash(
  dialogue: string,
  voiceId: string
): Promise<string> {
  return sha256Hex(`${spokenText(dialogue)}|${voiceId}`);
}
