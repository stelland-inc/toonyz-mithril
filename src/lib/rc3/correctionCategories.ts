/**
 * #1072: the categories a PD can give a script correction, in the order the chips show. IDs match
 * `mithril-backend/app/core/rc3_corrections.py` (the backend refuses any other); each `key` is a literal translation key.
 */
export const RC3_CORRECTION_CATEGORIES = [
  { id: 'event_missing', key: 'rc3_correction_cat_event_missing' },
  { id: 'promise_terms_missing', key: 'rc3_correction_cat_promise_terms_missing' },
  { id: 'cause_missing', key: 'rc3_correction_cat_cause_missing' },
  { id: 'order_wrong', key: 'rc3_correction_cat_order_wrong' },
  { id: 'place_time_merged', key: 'rc3_correction_cat_place_time_merged' },
  { id: 'speaker_wrong', key: 'rc3_correction_cat_speaker_wrong' },
  { id: 'spoken_line_in_action', key: 'rc3_correction_cat_spoken_line_in_action' },
  { id: 'speech_level_wrong', key: 'rc3_correction_cat_speech_level_wrong' },
  { id: 'voice_off', key: 'rc3_correction_cat_voice_off' },
  { id: 'tone_shifted', key: 'rc3_correction_cat_tone_shifted' },
  { id: 'invented', key: 'rc3_correction_cat_invented' },
  { id: 'too_long', key: 'rc3_correction_cat_too_long' },
  { id: 'wording', key: 'rc3_correction_cat_wording' },
  { id: 'other', key: 'rc3_correction_cat_other' },
] as const;

export type Rc3CorrectionCategoryId = (typeof RC3_CORRECTION_CATEGORIES)[number]['id'];

export const RC3_CORRECTION_CHIPS_LABEL_KEY = 'rc3_correction_chips_label' as const;
