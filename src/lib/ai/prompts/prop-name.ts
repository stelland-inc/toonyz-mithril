import type { PromptTemplate } from './types';

// ---------------------------------------------------------------------------
// generate_prop_sheet/generate-name
// ---------------------------------------------------------------------------
// IP→Video only (see docs/updates/2026-09-29-*.md): a name generated here is
// fixed at prop-creation time and never programmatically renamed afterward, so
// it's safe for @-mention matching (which re-resolves @Name against the
// CURRENT name every time) without the staleness/canon-drift risk a rename
// would carry in the storyboard-based (webnovel-trailer) flow.

export interface PropNameVars {
  description: string;
  category: 'character' | 'object' | 'background';
  /** Output language override; defaults to the language of the description. */
  language?: 'ko' | 'en';
}

export const propNameV1: PromptTemplate<PropNameVars> = {
  id: 'prop-name-v1',
  version: '1.0.0',
  model: 'gemini-3.5-flash-lite',
  render: ({ description, category, language }) => `Give a short display name for this ${category === 'character' ? 'character' : category === 'background' ? 'background location (a place/setting)' : 'item/prop'}, based on its description below.

Rules:
- Respond with ONLY the name. No quotes, no punctuation around it, no explanation.
- 10 characters or fewer (count characters, not words — this includes Korean/Japanese/Chinese text, where 10 characters is enough for a short phrase).
- ${language === 'ko' ? 'Write the name in Korean.' : language === 'en' ? 'Write the name in English.' : 'Same language as the description below.'}
${category === 'background' ? '- Name the PLACE only (e.g. a rooftop at night, a school corridor, a riverside path). Ignore camera/shot wording, art style and lighting boilerplate in the description.\n' : ''}- Prefer a proper-noun-style name over a generic label when the description implies one (e.g. a person's name, or an evocative item name), but a short descriptive label is fine if no name is implied.

Description:
${description}`,
};
