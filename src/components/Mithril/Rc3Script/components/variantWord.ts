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

/** Audit P2.2 (UX-13): an id's variant word (CHILD, PRESENT …) in the PD's language, else the word itself. */
export function variantWord(t: (key: TranslationKey) => string, token: string): string {
  const key = VARIANT_KEYS[token.toUpperCase()];
  return key ? t(key) : token.toLowerCase();
}
