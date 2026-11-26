import type { TranslationKey } from "@/lib/i18n";

const VARIANT_KEYS: Record<string, TranslationKey> = {
  CHILD: "rc3_label_variant_child",
  YOUNG: "rc3_label_variant_young",
  PRESENT: "rc3_label_variant_present",
  ADULT: "rc3_label_variant_adult",
  PAST: "rc3_label_variant_past",
  FUTURE: "rc3_label_variant_future",
  OLD: "rc3_label_variant_old",
};

/**
 * Step 3 raw-ID follow-up: the key of an id's variant word, or null when the word has none. The same lookup as
 * `variantWord` below, which is unchanged; Step 3 uses it to tell a known word from an unknown one.
 */
export function variantKeyOf(token: string): TranslationKey | null {
  return VARIANT_KEYS[token.toUpperCase()] ?? null;
}

/** Audit P2.2 (UX-13): an id's variant word (CHILD, PRESENT …) in the PD's language, else the word itself. */
export function variantWord(t: (key: TranslationKey) => string, token: string): string {
  const key = VARIANT_KEYS[token.toUpperCase()];
  return key ? t(key) : token.toLowerCase();
}
